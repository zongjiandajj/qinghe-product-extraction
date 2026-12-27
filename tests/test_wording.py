import json
from collections import Counter
from pathlib import Path

import pytest

from app.domain import Item, clean, schema
from scripts.dataset import read, verify
from scripts.train import training_rows
from scripts.wording import rephrase


def test_paired_training_inputs():
    original, varied = [
        json.loads(Path(f"configs/{name}.json").read_text()) for name in ("original", "varied")
    ]
    left, right = training_rows(original), training_rows(varied)
    assert original | {"wording": "varied"} == varied
    assert training_rows({}) == left == read("train")
    assert len(left) == len(right) == varied["steps"] == 192
    assert sum(a["text"] != b["text"] for a, b in zip(left, right, strict=True)) == 144
    for a, b in zip(left, right, strict=True):
        assert dict(a, text=b["text"]) == b
    verify({"varied": right, "validation": read("validation"), "test": read("test")})
    with pytest.raises(ValueError):
        training_rows({"wording": "unseen"})
    with pytest.raises(ValueError):
        rephrase(read("unseen")[0])


def test_new_families_and_text_evidence():
    prior = [r for k in ("train", "validation", "test", "forms", "challenge") for r in read(k)]
    holdout = read("unseen")
    assert len({clean(r["text"]) for r in holdout}) == len({r["id"] for r in holdout}) == 30
    assert Counter(r["group"] for r in holdout) == {"alias": 12, "prose": 12, "omit": 6}
    assert Counter(r["category"] for r in holdout) == {"服饰": 10, "杯壶": 10, "数码": 10}
    families = {r["gold"]["品类"] for r in holdout}
    assert len(families) == 30 and families.isdisjoint(r["gold"].get("品类") for r in prior)
    for row in holdout:
        item = Item(category=row["category"], text=row["text"])
        assert row["gold"].keys() <= schema(item.category)["properties"].keys()
        assert all(v in clean(item.text) for v in row["gold"].values())
        assert ("价格" not in row["gold"]) == (row["group"] == "omit")


def test_paired_report_validates_rows_and_recomputes_archives(tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.wording import MODELS, compare
    from scripts.evaluate import score

    archives = {k: json.loads(Path(f"docs/results/wording-{k}.json").read_text()) for k in MODELS}
    with TestClient(create_app(tmp_path / "db", kind="rules")) as client:
        result = client.get("/api/wording").raise_for_status().json()
        assert client.get("/api/jobs").json() == []
    assert len(result["samples"]) == sum(result["movements"].values()) == 30
    for model, saved in archives.items():
        rows = saved["rows"]
        assert [
            {k: r[k] for k in ("id", "group", "category", "text", "gold")} for r in rows
        ] == read("unseen")
        assert score(rows) == saved["metrics"]
        for group, stats in result["tables"][model].items():
            selected = [row for row in rows if group == "all" or row["group"] == group]
            m = score(selected)
            assert stats["f1"] == m["raw"]["f1"]
            assert stats["correct"] == m["counts"]["correct"]
            assert stats["n"] == len(selected)
    for mode in ("original", "varied"):
        folder = Path("docs/results/wording") / mode
        run = json.loads((folder / "run.json").read_text())
        assert run["config"] == json.loads(Path(f"configs/{mode}.json").read_text())
        history = [json.loads(line) for line in (folder / "history.jsonl").read_text().splitlines()]
        assert [d["step"] for d in history] == list(range(1, 193))
        points = [d for d in history if "val_loss" in d]
        assert len(points) == 6
        assert min(points, key=lambda d: d["val_loss"])["step"] == int(
            (folder / "best_step.txt").read_text()
        )
        assert archives[mode]["settings"]["adapter"] == f"runs/wording/{mode}/best"
    changed = archives["varied"]["rows"]
    changed.reverse()
    assert compare(archives) == result
    changed[0]["text"] += "x"
    with pytest.raises(ValueError):
        compare(archives)
    changed[0] = changed[1]
    with pytest.raises(ValueError):
        compare(archives)


@pytest.mark.parametrize(
    "output", ["{", "null", "[]", '{"售价":"9元"}', '{"价格":"9元"}', '{"包装":"盒","包装":"袋"}']
)
def test_price_omission_does_not_reward_invalid_predictions(output):
    from app.wording import omit_ok

    assert not omit_ok({"group": "omit", "category": "服饰", "raw": output})
    assert omit_ok({"group": "omit", "category": "数码", "raw": '{"品牌":"一叶"}'})


def test_varied_adapter_regression_archives():
    from app.prices import compare
    from scripts.evaluate import score
    from scripts.price_pairs import expand

    root = Path("docs/results/wording/varied")
    for split in ("test", "challenge", "forms", "pairs-adapter"):
        archived = json.loads((root / f"{split}.json").read_text())
        rows = archived["rows"]
        if split == "pairs-adapter":
            assert archived["kind"] == "adapter" and archived["device"] == "mps"
            expected = expand(read("price_pairs"))
            assert [compare(rows, s)["correct"] for s in ("raw", "validated", "review")] == [
                3,
                5,
                5,
            ]
        else:
            assert archived["settings"]["split"] == split
            assert archived["settings"]["adapter"] == "runs/wording/varied/best"
            assert score(rows) == archived["metrics"]
            expected = read(split)
        assert [{k: r[k] for k in ("id", "category", "text", "gold")} for r in rows] == expected
