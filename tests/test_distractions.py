from collections import Counter

from jsonschema import Draft202012Validator

from app.domain import EXTRA, clean, schema
from scripts.dataset import read
from scripts.distractions import expand
from scripts.wording import rephrase


def test_frozen_distractions_change_only_one_amount():
    old = [
        row
        for split in ["train", "validation", "test", "unseen", "forms", "challenge"]
        for row in read(split)
    ] + [rephrase(row) for row in read("train")]
    names = {r["gold"].get("商品名称") for r in old + read("price_pairs")}
    prior = {clean(r["text"]) for r in old}
    rows = expand()
    assert len(rows) == len({clean(r["text"]) for r in rows}) == 24
    assert not prior.intersection(clean(r["text"]) for r in rows)
    assert len({r["gold"]["商品名称"] for r in rows}) == 12
    assert Counter((r["category"], "价格" in r["gold"]) for r in rows) == {
        (c, expected): 4 for c in EXTRA for expected in (True, False)
    }
    for i, case in enumerate(read("distractions")):
        a, b = rows[i * 2 : i * 2 + 2]
        assert case["id"] == f"D{i + 1:02}"
        assert a["id"] == case["id"] + "a" and b["id"] == case["id"] + "b"
        assert a["category"] == b["category"] == case["category"]
        assert a["gold"] == b["gold"] == case["gold"]
        assert a["text"] == case["text"] and b["text"] == a["text"] + "；" + case["extra"]
        assert a["gold"]["商品名称"] not in names
        assert all(value in clean(a["text"]) for value in a["gold"].values())
        Draft202012Validator(schema(a["category"])).validate(a["gold"])


def test_frozen_predictions_and_routes(tmp_path):
    import json
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.distractions import report
    from app.domain import Item, rules
    from app.inference import Hybrid
    from app.main import create_app
    from scripts.evaluate import score
    from scripts.run_distractions import CONFIG

    root = Path("docs/results/distractions")
    inputs = expand()
    assert json.loads((root / "inputs.json").read_text()) == inputs
    data = report(root)
    with TestClient(create_app(tmp_path / "db", kind="rules")) as client:
        assert client.get("/api/distractions").raise_for_status().json() == data
        assert not client.get("/api/jobs").json()
    for name, (_, adapter) in CONFIG.items():
        record = json.loads((root / f"{name}.json").read_text())
        assert record["adapter"] == adapter
        rows = [dict(r, **p) for r, p in zip(inputs, record["predictions"], strict=True)]
        assert score(rows)["raw"]["f1"] == data[name]["metrics"]["f1"]
        assert all(p["ms"] >= 0 for p in rows)
    for i, row in enumerate(inputs):

        def output(name, idx=i):
            return data[name]["pairs"][idx // 2]["sides"][idx % 2]

        item = Item(category=row["category"], text=row["text"])
        assert output("rules")["output"] == rules(item)
        branch, _ = Hybrid(None).select(item)
        assert output("hybrid")["route"] == branch
        assert (
            output("hybrid")["output"]
            == output("rules" if branch == "rules" else "varied")["output"]
        )


def test_rejected_output_cannot_count_as_correct_omission():
    from app.distractions import assess

    row = expand()[4]
    assert "价格" not in row["gold"]
    for value in ['{"价格":"27元","价格":"29元"}', '{"额外":"9元"}', "false", "not JSON"]:
        result = assess(dict(row, raw=value))
        assert not result["raw_ok"] and not result["review_ok"] and not result["exact"]
    empty = assess(dict(row, raw="{}"))
    assert empty["raw_ok"] and not empty["exact"]
    bad = assess(dict(row, raw='{"价格":"27元"}'))
    assert not bad["raw_ok"] and bad["review_ok"]
