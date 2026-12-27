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
