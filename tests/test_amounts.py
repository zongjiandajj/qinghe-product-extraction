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


@pytest.mark.parametrize("suffix", ["已作废", "已被取消", "无效", " 已取消"])
@pytest.mark.parametrize("first", [True, False])
def test_an_explicitly_withdrawn_tag_cannot_mask_the_only_live_price(suffix, first):
    from app.domain import review_candidates, rules

    old = "现价：119元" + suffix
    active = "售价：129元"
    text = "商品名称：松雨杯；品类：水杯；容量：600ml；" + "；".join(
        [old, active] if first else [active, old]
    )
    item = Item(category="杯壶", text=text)
    result = review_candidates(item, rules(item))
    assert result["values"]["价格"] == "129.00" and not result["issues"]
    assert not result["required_missing"]
    assert [v["quote"] for v in result["amounts"] if v["kind"] == "excluded"] == ["119元"]
    assert "价格" not in check(text, "119元")["values"]


@pytest.mark.parametrize(
    "other",
    [
        "现价：119元",
        "现价：119元待确认",
        "现价：119元已作废吗",
        "现价：119元已作废或继续使用",
        "现价：119元取消后待定",
    ],
)
def test_live_or_ambiguous_alternative_still_blocks_approval(other):
    result = check("售价：129元；" + other, "129元")
    assert "价格" not in result["values"] and result["issues"]


def test_only_withdrawn_label_is_not_a_price():
    from app.domain import rules

    item = Item(category="服饰", text="售价：99元已作废")
    assert "价格" not in json.loads(rules(item))
    assert "价格" in check(item.text)["required_missing"]


@pytest.mark.parametrize(
    "suffix",
    [
        "已作废吗",
        "已作废？",
        "取消后待定",
        "待确认",
        "无效还是有效",
        "是否有效",
        "还没确认",
        "待定",
    ],
)
@pytest.mark.parametrize("before", [True, False])
def test_unclear_status_in_a_note_blocks_otherwise_valid_price(suffix, before):
    note = "备注：现价119元" + suffix
    text = "；".join([note, "售价：129元"] if before else ["售价：129元", note])
    result = check(text, "129元")
    assert "价格" not in result["values"]
    assert "价格" in result["required_missing"]
    assert [s["quote"] for s in result["conflicts"]["价格"]] == (
        ["119元", "129元"] if before else ["129元", "119元"]
    )
    assert [a["quote"] for a in result["amounts"] if a["kind"] == "uncertain"] == ["119元"]
    assert any("尚未确认" in issue for issue in result["issues"])


@pytest.mark.parametrize(
    "text", ["报价88元吗？", "报价88元？", "现价88元对吗", "售价88元是不是写错了"]
)
def test_a_question_never_confirms_a_price(text):
    report = check(text, "88元")
    assert "价格" not in report["values"] and report["amounts"][0]["kind"] == "uncertain"


@pytest.mark.parametrize("suffix", ["已作废", "已被取消", "无效", "有误", "写错了"])
def test_explicit_retraction_in_a_sentence_does_not_mask_a_new_quote(suffix):
    result = check(f"备注：现价119元{suffix}，实际售价129元。", "129元")
    assert result["values"]["价格"] == "129.00"
    assert [n["kind"] for n in result["amounts"]] == ["excluded", "offer"]
