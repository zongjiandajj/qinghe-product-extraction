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
