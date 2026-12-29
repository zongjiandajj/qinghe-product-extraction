import json

import pytest

from app.domain import Item, clean, review_fields
from app.inference import Hybrid


@pytest.mark.parametrize(
    "category,key,text,quotes",
    [
        ("数码", "功率", "🔋电池65Wh，输入20W，输出65W", ["20W", "65W"]),
        ("杯壶", "容量", "大杯能装０．５Ｌ，小杯装350毫升，流量90ml/min", ["0.5L", "350毫升"]),
        ("数码", "功率", "功率:60W；另有标准版0.04kW", ["60W", "0.04kW"]),
        ("杯壶", "容量", "容量:350毫升；净容量:0.6L", ["350毫升", "0.6L"]),
    ],
)
def test_conflict_even_with_one_or_no_prediction(category, key, text, quotes):
    item = Item(category=category, text=text)
    for data in ({}, {key: quotes[0]}, {key: quotes[1]}):
        result = review_fields(item, json.dumps(data))
        assert key in result["required_missing"] and key not in result["values"]
        assert result["issues"].count(key + " · 多个候选值") == 1
        spans = result["conflicts"][key]
        assert [s["quote"] for s in spans] == quotes
        assert [clean(text)[s["start"] : s["end"]] for s in spans] == quotes


@pytest.mark.parametrize(
    "category,key,text,quote",
    [
        ("杯壶", "容量", "每分钟500mL", "500mL"),
        ("杯壶", "容量", "净水流速为500mL", "500mL"),
        ("杯壶", "容量", "滤水500毫升每秒", "500毫升"),
        ("数码", "功率", "耗电量50瓦·小时", "50瓦"),
        ("数码", "功率", "型号：65W", "65W"),
        ("数码", "功率", "没有输出功率65W", "65W"),
    ],
)
def test_disallow_rate_energy_or_model_code(category, key, text, quote):
    item = Item(category=category, text=text)
    assert key in review_fields(item, json.dumps({key: quote}))["required_missing"]


@pytest.mark.parametrize(
    "category,key,text,quote",
    [
        ("杯壶", "容量", "流速500mL每分钟，实际能装500mL，合0.5L", "500mL"),
        ("数码", "功率", "型号65W；电池50Wh；额定功率为65W，合0.065千瓦", "65W"),
        ("数码", "功率", "不支持100W，实际输出65W", "65W"),
    ],
)
def test_keep_valid_later_measurement(category, key, text, quote):
    result = review_fields(Item(category=category, text=text), json.dumps({key: quote}))
    assert result["evidence"][key]["start"] == text.rindex(quote)
    assert not result["conflicts"]


def test_hybrid_cannot_auto_route_one_tag_with_competing_spec():
    item = Item(category="杯壶", text="品名:随行杯;品类:水杯;容量:500mL;价格:99元;小杯仅装250mL")
    assert Hybrid.decision(item)[0] == "adapter"
