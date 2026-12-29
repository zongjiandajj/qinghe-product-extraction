import json

import pytest

from app.domain import Item, clean, review_candidates
from app.inference import Hybrid


def check(text, value):
    return review_candidates(Item(category="服饰", text=text), json.dumps({"尺码": value}))


@pytest.mark.parametrize(
    "text,value",
    [
        ("只有红色款", "红色"),
        ("售价90元", "90元"),
        ("尺码:90元", "90元"),
        ("可选 M / L", "M"),
        ("可选 M / L", "L"),
        ("版型为宽松", "宽松"),
        ("尺码:修身", "修身"),
        ("衬衣只有XXL码", "L"),
        ("号型为165/88A", "88A"),
        ("号型为165/88A", "165"),
        ("均码仅适合165cm", "165"),
        ("型号:S", "S"),
        ("仅售90元", "90"),
        ("供货号AB-123", "123"),
        ("库存90件", "90"),
        ("腰围31英寸", "31"),
        ("尺码:M/L", "M/L"),
        ("现有M或L码", "L"),
        ("两个规格M、L", "M"),
        ("款号:XL-4", "XL"),
    ],
)
def test_reject_fit_fragments_and_unrelated_codes(text, value):
    report = check(text, value)
    assert "尺码" in report["required_missing"]
    assert "尺码" not in report["values"] and "尺码" not in report["evidence"]
    assert any("尺码" in s for s in report["issues"])


@pytest.mark.parametrize(
    "text,value",
    [
        ("号型165/88A", "165/88A"),
        ("尺码：均码", "均码"),
        ("还有90码", "90"),
        ("腰码31", "31"),
        ("有Ｍ，现价89元", "M"),
        ("尺码：４ｘｌ / 售价:90元", "4xl"),
        ("尺码:EU 40", "EU 40"),
        ("衣服是S码。", "S"),
        ("尺码:XL/品牌:风铃", "XL"),
    ],
)
def test_complete_sizes_retain_original_quote(text, value):
    report = check(text, value)
    assert report["values"]["尺码"] == value.upper()
    span = report["evidence"]["尺码"]
    assert clean(text)[span["start"] : span["end"]] == value


def test_choose_later_size_instead_of_partial_code():
    text = "有XL款，另有L码"
    assert check(text, "L")["evidence"]["尺码"]["start"] == text.rindex("L")


def test_rule_router_will_not_pass_fit_as_size():
    item = Item(category="服饰", text="品名:云衬衣;类别:衬衣;尺码:宽松;售价:99元")
    assert Hybrid.decision(item)[0] == "adapter"
