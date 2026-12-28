import json

import pytest

from app.domain import Item, clean, inspect


def check(text, value=None):
    item = Item(category="服饰", text=text)
    return inspect(item, json.dumps({"价格": value} if value else {}))


@pytest.mark.parametrize(
    "message",
    [
        "原售价88元",
        "历史售价88元",
        "参考售价88元",
        "之前售价88元",
        "建议零售价88元",
        "活动前价格88元",
        "最低报价88元",
        "吊牌价88元",
        "批发价格88元",
        "成本价格88元",
        "不是售价88元",
        "不能按售价88元",
        "售价88元已作废",
        "现价88元待确认",
        "售价88元有误",
    ],
)
def test_other_prices_cannot_authorize_manual_entry(message):
    report = check(message, "88元")
    assert "价格" not in report["values"]
    assert "价格" in report["required_missing"] and report["issues"]


def test_amount_notes_bind_to_normalized_source_without_a_prediction():
    text = "🎒原价：２９９元；订金：38元；运费8元；现价：168元；另有报价20美元"
    report = check(text)
    notes = report["amounts"]
    assert [m["quote"] for m in notes] == ["299元", "38元", "8元", "168元", "20美元"]
    assert [m["kind"] for m in notes] == ["excluded"] * 3 + ["offer", "excluded"]
    assert not report["values"]
    for row in notes:
        assert clean(text)[row["start"] : row["end"]] == row["quote"]
    assert check(text, "168元")["values"]["价格"] == "168.00"


@pytest.mark.parametrize("extra", ["报价在80至120元", "价格约99元", "报价大约99元", "售价低至88元"])
def test_open_or_estimated_offer_blocks_parallel_fixed_price(extra):
    result = check(f"现价99元。另有{extra}", "99元")
    assert "价格" not in result["values"]
    assert [n["kind"] for n in result["amounts"]] == ["offer", "uncertain"]
    assert result["conflicts"]["价格"][-1]["quote"] == result["amounts"][-1]["quote"]


def test_old_price_does_not_conflict_with_current_price():
    report = check("原售价99元，整件报价129元。", "129元")
    assert report["values"]["价格"] == "129.00"
    assert not report["conflicts"] and not report["issues"]
