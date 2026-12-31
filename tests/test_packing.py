import json
from collections import Counter
from pathlib import Path

import pytest

from app.domain import Item, review_fields
from app.packing import MODES, cases, report, score, validate

ARCHIVE = Path("docs/results/packing")


def test_only_two_factors_change_and_no_names_reused():
    rows = cases()
    assert len(rows) == len(set(r["id"] for r in rows)) == len(set(r["text"] for r in rows)) == 48
    assert set(Counter((r["category"], r["style"]) for r in rows).values()) == {8}
    prior = [p.read_text() for p in Path("data").glob("*.jsonl") if p.name != "packing.jsonl"]
    for ix in range(0, 48, 4):
        group = rows[ix : ix + 4]
        base, delivery, pack, both = group
        assert tuple(r["id"].split("-")[1] for r in group) == MODES
        assert not any(base["expected"]["商品名称"] in s for s in prior)
        assert base["expected"] == delivery["expected"]
        assert (
            pack["expected"]
            == both["expected"]
            == base["expected"] | {"包装": pack["expected"]["包装"]}
        )
        assert all(r["text"].startswith(base["text"]) for r in group)
        assert set(both["text"].split("；")) == set(
            (delivery["text"] + "；" + pack["text"]).split("；")
        )
        assert all(all(v in r["text"] for v in r["expected"].values()) for r in group)


@pytest.mark.parametrize(
    "bad", ["id", "category", "text", "raw", "ms", "missing", "inputs_sha256", "adapter"]
)
def test_refuse_misaligned_record(bad):
    batch = json.loads((ARCHIVE / "varied.json").read_text())
    if bad == "missing":
        batch["predictions"].pop()
    elif bad in batch:
        batch[bad] = "bad"
    else:
        batch["predictions"][0][bad] = None
    with pytest.raises(ValueError):
        validate(batch, "varied", cases())


def test_invalid_never_counts_as_correct_absence():
    row = cases()[0]
    for raw in ('{"品牌":"a","品牌":"b"}', "[]", "not json"):
        result = score(row, raw)
        assert not any(result[k] for k in ("valid", "exact", "ready", "packing"))
    missed = cases()[2]
    result = score(missed, json.dumps(row["expected"]))
    assert result["ready_wrong"] and result["different"] == ["包装"]


@pytest.mark.parametrize(
    "arm,raw,correct,wrong,groups",
    [
        ("rules", 24, 24, 0, 6),
        ("varied", 35, 35, 0, 4),
        ("varied_hybrid", 40, 40, 0, 7),
        ("mention", 19, 19, 4, 2),
        ("mention_hybrid", 24, 24, 4, 6),
    ],
)
def test_frozen_packing(arm, raw, correct, wrong, groups):
    data = report(ARCHIVE)
    assert Counter(r["route"] for r in data["routes"].values()) == {"adapter": 24, "rules": 24}
    s = data["arms"][arm]["summary"]
    assert (s["literal"], s["ready_exact"], s["ready_wrong"], s["complete"]) == (
        raw,
        correct,
        wrong,
        groups,
    )
    assert s["ready"] == correct + wrong and s["false_fill"] == 0


@pytest.mark.parametrize(
    "text,value",
    [
        ("功率12W；采用吸塑盒包装", "12W"),
        ("净容量：1.5L", "1.5L"),
        ("功率：１２ 瓦", "12 瓦"),
        ("新客包邮", "新客"),
        ("首单专享免邮", "首单"),
        ("仅会员可享免费配送", "会员"),
        ("拼团成功免运费", "拼团成功"),
        ("领券后免邮", "领券后"),
    ],
)
def test_package_cannot_be_a_measurement_or_benefit_fragment(text, value):
    result = review_fields(Item(category="数码", text=text), json.dumps({"包装": value}))
    assert "包装" not in result["values"] and "包装" not in result["evidence"]
    assert any(i.startswith("包装") for i in result["issues"])


@pytest.mark.parametrize("value", ["会员礼盒", "12W专用盒", "牛皮纸盒"])
def test_keep_physical_package(value):
    result = review_fields(
        Item(category="数码", text=f"包装：{value}；会员免邮"), json.dumps({"包装": value})
    )
    assert result["values"]["包装"] == value
