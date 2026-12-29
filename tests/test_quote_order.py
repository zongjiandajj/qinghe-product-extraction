import json
from collections import Counter

import pytest

from app.distractions import fingerprint
from app.domain import clean
from scripts.dataset import read
from scripts.quote_order import cases, summarize


def test_one_price_before_or_after_distractor_and_two_live_prices():
    rows = cases()
    assert len(rows) == len({r["id"] for r in rows}) == len({r["text"] for r in rows}) == 36
    assert Counter(r["category"] for r in rows) == {"杯壶": 12, "服饰": 12, "数码": 12}
    other = {
        clean(row["text"])
        for split in ("train", "validation", "unseen", "test", "challenge", "forms")
        for row in read(split)
    }
    for a, b, c in zip(rows[::3], rows[1::3], rows[2::3], strict=True):
        assert all(clean(x["text"]) not in other for x in (a, b, c))
        start, x, y = a["text"].rsplit("；", 2)
        assert b["text"] == "；".join((start, y, x))
        assert a["target"] == b["target"] and x == "售价：" + a["target"]
        assert c["text"].startswith(start + "；" + x + "；现价：")
        assert c["target"] is None and a["target"] not in c["text"].split("现价：")[-1]
        assert a["id"].partition("-")[0] == c["id"].partition("-")[0] == b["id"].partition("-")[0]


def test_order_metric_separates_invalid_objects_and_wrong_prices():
    rows = cases()
    predictions = [
        {"id": r["id"], "raw": json.dumps({"价格": r["target"]} if r["target"] else {})}
        for r in rows
    ]
    batch = dict(predictions=predictions, inputs_sha256=fingerprint(rows))
    assert summarize(batch)["summary"]["raw"]["all_three"] == 12
    predictions[0]["raw"] = '{"价格":"179元"}'
    predictions[2]["raw"] = '{"价格":"139元","价格":"179元"}'
    predictions[4]["raw"] = "{}"
    predictions[5]["raw"] = '{"价格":"99元"}'
    predictions.reverse()
    result = summarize(batch)["summary"]
    assert result["raw"] == dict(
        both=10,
        first_only=1,
        last_only=1,
        conflict_correct=10,
        conflict_invalid=1,
        conflict_false_fill=1,
        all_three=10,
    )
    assert result["review"]["conflict_correct"] == 11
    assert not result["conflict_ready"]
    with pytest.raises(ValueError):
        summarize(dict(batch, inputs_sha256="bad"))
    with pytest.raises(ValueError):
        summarize(dict(batch, predictions=predictions + [predictions[0]]))


def test_fixed_runs_replay():
    from pathlib import Path

    from app.spec_pairs import ARMS

    expected = {"rules": (9, 9, 18), "varied": (3, 0, 8), "mention": (1, 0, 7)}
    for name, adapter in ARMS.items():
        batch = json.loads(Path(f"docs/results/quote-order/{name}.json").read_text())
        assert (batch["model"], batch["adapter"], batch["device"]) == (
            name,
            adapter,
            "mps" if adapter else "cpu",
        )
        scores = summarize(batch)
        assert all(batch[k] == v for k, v in scores.items())
        result = scores["summary"]
        assert result["raw"]["all_three"] == result["conflict_ready"] == 0
        assert (
            result["raw"]["both"],
            result["review"]["all_three"],
            result["valid_ready"],
        ) == expected[name]
