import json
from collections import Counter

import pytest

from app.distractions import fingerprint
from app.domain import clean
from app.quote_order import cases, summarize
from scripts.dataset import read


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

    from app.quote_order import aggregate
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
        result = aggregate(batch["details"])
        assert batch["summary"] == result
        assert result["raw"] == scores["summary"]["raw"]
        assert all(r["raw"] == scores["details"][k]["raw"] for k, r in batch["details"].items())
        assert {
            k.split("-")[0] for k, r in batch["details"].items() if scores["details"][k] != r
        } <= {"Q04", "Q08", "Q12"}
        assert result["raw"]["all_three"] == result["conflict_ready"] == 0
        assert (
            result["raw"]["both"],
            result["review"]["all_three"],
            result["valid_ready"],
        ) == expected[name]


def test_live_rules_against_frozen_outputs(tmp_path):
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.quote_order import report

    root = Path("docs/results/quote-order")
    result = report(root)
    with TestClient(create_app(tmp_path / "new.db", kind="rules")) as client:
        assert client.get("/api/quote-order").raise_for_status().json() == result
        assert not client.get("/api/jobs").json()
    old, new = [result["arms"][name] for name in ("rules", "current")]
    assert new["summary"]["review"]["all_three"] == 12
    assert new["summary"]["valid_ready"] == 24 and new["summary"]["conflict_ready"] == 0
    assert old["summary"]["valid_ready"] == 18
    assert {k for k in old["output"] if old["output"][k] != new["output"][k]} == {
        "Q04-last",
        "Q08-last",
        "Q12-last",
    }
    for path in root.glob("*.json"):
        (tmp_path / path.name).write_bytes(path.read_bytes())
    changed = json.loads((tmp_path / "rules.json").read_text())
    changed["summary"]["valid_ready"] += 1
    (tmp_path / "rules.json").write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="归档判分"):
        report(tmp_path)
