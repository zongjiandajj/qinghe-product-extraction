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


@pytest.mark.parametrize(
    "text,expected",
    [
        ("🎁尺码：Ｍ；另有尺码：Ｌ", ["M", "L"]),
        ("可选M、L、XL", ["M", "L", "XL"]),
        ("尺码：M；L码有货", ["M", "L"]),
        ("尺码：XS、S 或 M码", ["XS", "S", "M"]),
        ("尺码：M，L", ["M", "L"]),
        ("号型：165/88A；另有号型170/92A", ["165/88A", "170/92A"]),
        ("尺码：EU 40；尺码：EU 42", ["EU 40", "EU 42"]),
        ("尺码：均码；可选大码XL码", ["均码", "XL"]),
    ],
)
def test_all_declared_sizes_are_located_even_without_a_model_value(text, expected):
    item = Item(category="服饰", text=text)
    for fields in [{}, *({"尺码": x} for x in expected)]:
        r = review_candidates(item, json.dumps(fields))
        assert "尺码" not in r["values"] and "尺码" in r["required_missing"]
        spans = r["conflicts"]["尺码"]
        assert [s["quote"] for s in spans] == expected
        assert [clean(text)[s["start"] : s["end"]] for s in spans] == expected
        assert any("多个候选值" in message for message in r["issues"])


@pytest.mark.parametrize(
    "suffix",
    [
        "M售罄",
        "XL已缺货",
        "均码已下架",
        "S码无货",
        "L码 暂无库存",
        "M待确认",
        "L已售完",
        "XL断货",
        "M、L",
        "M 或 L",
    ],
)
def test_stock_notes_or_alternatives_cannot_be_the_size(suffix):
    item = Item(category="服饰", text="名称：新款；品类：风衣；价格：129元；尺码：" + suffix)
    assert Hybrid.decision(item)[0] == "adapter"
    for value in [suffix, suffix[0]]:
        report = check(item.text, value)
        assert "尺码" not in report["values"] and "尺码" in report["required_missing"]


@pytest.mark.parametrize(
    "text,value",
    [
        ("尺码：M；尺码为m", "M"),
        ("型号:XL；尺码:L；售价:98元", "L"),
        ("号型:165/88A，胸围88厘米", "165/88A"),
        ("尺码:EU 40；库存4件", "EU 40"),
        ("尺码:M；不提供L码", "M"),
        ("尺码:M；型号:L", "M"),
        ("尺码:3XL；货号:4XL-12", "3XL"),
        ("尺码:M；库存：20件；售价：19元", "M"),
    ],
)
def test_no_conflict_for_unrelated_codes_or_repeated_size(text, value):
    report = check(text, value)
    assert report["values"]["尺码"] == value.upper()
    assert not report["conflicts"].get("尺码")


@pytest.mark.parametrize(
    "tail",
    [
        "M；库存：0件",
        "M；库存为零",
        "M；库存为０",
        "M；库存 0.00 件",
        "M；暂时缺货",
        "M（已售罄）",
        "M，已下架",
        "M；无库存",
        "M；库存0件",
        "M；剩余库存：0",
        "M；库存: 00 件",
        "M｜售完",
        "M；库存：零件",
    ],
)
def test_sold_size_evidence_survives_an_empty_model_output(tail):
    text = "尺码：" + tail
    for value in ("M", tail, None):
        fields = {} if value is None else dict(尺码=value)
        r = review_candidates(Item(category="服饰", text=text), json.dumps(fields))
        assert "尺码" not in r["values"]
        assert "尺码" in r["required_missing"]
        assert r["conflicts"]["尺码"] == [dict(quote="M", start=3, end=4)]
        assert any("库存" in issue for issue in r["issues"])


@pytest.mark.parametrize(
    "tail",
    [
        "待补充",
        "待定",
        "未填写",
        "请咨询客服",
        "未标注",
        "暂未提供",
        "待更新",
        "见详情页",
        "暂无尺码",
    ],
)
def test_missing_size_is_not_an_arbitrary_literal(tail):
    assert "尺码" in check("尺码：" + tail, tail)["required_missing"]


@pytest.mark.parametrize(
    "suffix",
    [
        "库存：10件",
        "库存：0.5件",
        "库存：01件",
        "库存不为零",
        "未售罄",
        "外仓库存：0件",
        "其他颜色已售罄",
        "库存:100",
        "库存：0元起",
        "库存：0.01",
        "历史库存：0件",
    ],
)
def test_inventory_controls(suffix):
    r = check("尺码:M；" + suffix, "M")
    assert r["values"]["尺码"] == "M" and not r["conflicts"]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("🧶历史库存：0件；尺码：Ｍ；库存：０件", ["库存:0件"]),
        ("尺码:L码（暂时无货）", ["暂时无货"]),
        ("已售罄；尺码:L；库存为零", ["已售罄", "库存为零"]),
        ("尺码:S已缺货；另有尺码:M；库存:0件", ["已缺货", "库存:0件"]),
        ("尺码:均码；已售罄", ["已售罄"]),
        ("库存:0件；尺码:待补充", ["库存:0件"]),
        ("尺码:EU 40 / 库存：０件", ["库存:0件"]),
    ],
)
def test_stock_notes_have_independent_source_offsets(text, expected):
    source = clean(text)
    report = review_candidates(Item(category="服饰", text=text), "{}")
    notes = report["stock_notes"]
    assert [p["quote"] for p in notes] == expected
    assert [source[p["start"] : p["end"]] for p in notes] == expected
    if "历史" in source:
        assert notes[0]["start"] == source.rindex("库存")
    assert "尺码" in report["required_missing"]
