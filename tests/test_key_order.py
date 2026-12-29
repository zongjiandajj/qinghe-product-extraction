import json
from pathlib import Path

import pytest

from app.inference import answer
from scripts.dataset import read
from scripts.key_order import by_mention
from scripts.train import training_rows


def test_only_training_target_order_changes():
    baseline = json.loads(Path("configs/varied.json").read_text())
    trial = json.loads(Path("configs/mention.json").read_text())
    assert trial == dict(baseline, target_order="mention")
    left, right = training_rows(baseline), training_rows(trial)
    assert left == right
    assert len(left) == len(right) == trial["steps"] == 192
    # Dict equality ignores key order. Verify the actual serialized targets too.
    changed = sum(answer(a["gold"]) != answer(b["gold"]) for a, b in zip(left, right, strict=True))
    assert changed == 187
    assert training_rows({"target_order": "canonical"}) == read("train")
    with pytest.raises(ValueError):
        training_rows({"target_order": "unknown"})


def test_longer_name_reserves_its_own_category_and_short_values():
    row = dict(
        id="train-0",
        text="名称：L系列衬衫；价格：85元；品类：衬衫；尺码：L",
        gold={"尺码": "L", "品类": "衬衫", "商品名称": "L系列衬衫", "价格": "85元"},
    )
    ordered = by_mention(row)
    assert list(ordered["gold"]) == ["商品名称", "价格", "品类", "尺码"]
    assert list(row["gold"])[0] == "尺码"
    with pytest.raises(ValueError):
        by_mention(dict(row, text="名称：L系列衬衫；价格：85元；尺码：L"))
    for split in ("test", "validation", "unseen", "forms", "challenge"):
        with pytest.raises(ValueError):
            by_mention(read(split)[0])
