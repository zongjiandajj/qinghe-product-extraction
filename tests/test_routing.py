import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

from app.domain import Item
from app.inference import Hybrid
from app.wording import report
from scripts.benchmark_routing import benchmark, quality, summary
from scripts.dataset import read

ROOT = Path("docs/results")


@pytest.mark.parametrize("checkpoint", ["best", "96", "192"])
def test_selector_replays_exact_branch_without_running_model(checkpoint):
    result = report(ROOT, checkpoint)
    assert result["routing"] == {"rules": 9, "adapter": 21}
    for sample in result["samples"]:
        item = Item(category=sample["category"], text=sample["text"])
        outputs = sample["outputs"]
        hybrid = Hybrid(lambda _, raw=outputs["varied"]["raw"]: raw)
        assert sample["route"] == hybrid.select(item)[0] and sample["reason"]
        assert outputs["hybrid"]["raw"] == hybrid(item)
        if sample["id"] == "U14":
            assert sample["route"] == "adapter"
        if sample["id"] == "U12":
            assert sample["route"] == "rules"
            assert outputs["hybrid"]["errors"] == []


def test_pairs_timing_and_quality_reproduce_live_output_hashes():
    saved = json.loads((ROOT / "routing-timing.json").read_text())
    runs = saved["runs"]
    assert summary(runs) == saved["timing"]
    assert saved["timing"]["hybrid"]["generations"] == 42
    assert saved["timing"]["adapter"]["generations"] == 60
    samples = {s["id"]: s for s in report(ROOT)["samples"]}
    assert len(samples) == 30 and len(runs) == 120
    for i, row in enumerate(read("unseen")):
        sample = samples[row["id"]]
        for lap in range(2):
            pair = runs[60 * lap + 2 * i : 60 * lap + 2 * i + 2]
            order = ["adapter", "hybrid"]
            assert [p["mode"] for p in pair] == (order if (lap + i) % 2 == 0 else order[::-1])
            for p in pair:
                assert p["lap"] == lap + 1 and p["id"] == row["id"] and p["ms"] > 0
                assert p["route"] == (sample["route"] if p["mode"] == "hybrid" else "adapter")
                key = "varied" if p["mode"] == "adapter" else "hybrid"
                raw = sample["outputs"][key]["raw"]
                assert hashlib.sha256(raw.encode()).hexdigest() == p["sha256"]
    for mode, key in [("adapter", "varied"), ("hybrid", "hybrid")]:
        rows = [
            dict(row, raw=samples[row["id"]]["outputs"][key]["raw"], ms=0) for row in read("unseen")
        ]
        assert quality(rows) == saved["quality"][mode]


def test_benchmark_actually_calls_both_branches_and_rejects_unstable_outputs():
    rows = read("unseen")[:4]
    calls = Counter()

    def count(item):
        calls[item.text] += 1
        return "{}"

    result = benchmark(rows, count)
    assert result["timing"]["hybrid"]["generations"] == 2
    assert list(calls.values()) == [3, 2, 2, 4]
    with pytest.raises(ValueError, match="样本缺失"):
        benchmark(rows + rows, count)
    answers = iter(["{}", "{}", '{"品牌":"雨"}'])
    with pytest.raises(ValueError, match="多轮结果不同"):
        benchmark(rows[:1], lambda _: next(answers))
