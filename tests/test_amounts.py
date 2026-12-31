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


@pytest.mark.parametrize(
    "fragment",
    [
        "满两件现价85元",
        "满３件售价：85元",
        "购买4件以上单价85元",
        "现价：85元（两件起购）",
        "仅限会员现价85元",
        "现价85元(会员专享)",
        "会员价85元",
        "限会员报价85元",
        "券后价85元",
        "领券后售价85元",
        "用券后现价85元",
        "现价：85元(需领券)",
        "成团后单价85元",
        "拼团成功现价85元",
        "报价85元（须成团）",
        "限首单现价85元",
        "新用户专享售价85元",
        "新客首单现价85元",
        "现价85元（仅新用户）",
    ],
)
def test_restricted_price_is_not_a_public_unit_price(fragment):
    blocked = check(fragment, "85元")
    assert not blocked["values"] and "价格" in blocked["required_missing"]
    assert blocked["amounts"][0]["kind"] == "excluded"
    assert "条件价" in blocked["amounts"][0]["reason"]
    assert any("普通单件售价" in issue for issue in blocked["issues"])
    for text in (fragment + "；售价：105元", "售价：105元；" + fragment):
        accepted = check(text, "105元")
        assert accepted["values"]["价格"] == "105.00"
        assert not accepted["issues"]
        assert "价格" not in check(text, "85元")["values"]


def test_restricted_price_with_the_same_amount_uses_the_unconditional_occurrence():
    text = "会员价85元；售价：85元"
    result = check(text, "85元")
    assert result["evidence"]["价格"]["start"] == text.rindex("85元")


@pytest.mark.parametrize("extra", ["满2件免邮", "会员有赠品", "用券后运费0元", "新客首单立减10元"])
def test_independent_benefits_do_not_reclassify_a_price(extra):
    result = check("单价85元，" + extra, "85元")
    assert result["values"]["价格"] == "85.00"


@pytest.mark.parametrize("note", ["现价：85元（需领券吗）", "现价：85元（会员专享或普通）"])
def test_ambiguous_price_note_keeps_conflict(note):
    result = check("售价：105元；" + note, "105元")
    assert "价格" not in result["values"] and result["issues"]


@pytest.mark.parametrize(
    "fragment",
    [
        "现价85元（需领券吗）",
        "报价85元(仅会员或普通用户)",
        "售价85元（会员价？）",
        "现价85元（限首单",
        "售价85元（待确认）",
    ],
)
def test_uncertain_condition_cannot_be_manually_accepted_even_without_colons(fragment):
    only = check(fragment, "85元")
    assert not only["values"] and only["amounts"][0]["kind"] == "uncertain"
    with_other = check("售价：105元；备注：" + fragment, "105元")
    assert "价格" not in with_other["values"] and len(with_other["conflicts"]["价格"]) == 2


@pytest.mark.parametrize(
    "terms",
    ["需领券后才享受", "仅会员可享", "首单专享", "下单满两件可享受", "会员专属", "仅限新用户"],
)
def test_prefix_also_covers_explicit_eligibility_phrases(terms):
    limited = check(terms + "售价85元", "85元")
    assert "价格" not in limited["values"] and limited["amounts"][0]["kind"] == "excluded"


def test_unrelated_delivery_benefit_does_not_require_membership():
    result = check("售价85元（满2件免邮）", "85元")
    assert result["values"]["价格"] == "85.00"


@pytest.mark.parametrize(
    "note",
    [
        "此价仅限会员",
        "此价需购买2件以上",
        "需要买满3件才享此价",
        "该价格为新客专享",
        "领券后才是这个价格",
        "拼团成功才享此价",
    ],
)
@pytest.mark.parametrize("gap", ["。", "；", "\n", "，"])
def test_explicit_condition_applies_to_immediately_preceding_amount(note, gap):
    text = "🎁售价：85元" + gap + note
    report = check(text, "85元")
    assert "价格" not in report["values"]
    (blocked,) = report["amounts"]
    assert blocked["kind"] == "excluded" and blocked["condition"]["quote"] == note
    span = blocked["condition"]
    assert clean(text)[span["start"] : span["end"]] == note
    assert any("普通单件售价" in issue for issue in report["issues"])


@pytest.mark.parametrize(
    "tail", ["此价是否需领券", "此价仅限会员吗？", "须成团才享此价？", "此价仅限会员或普通顾客"]
)
def test_unclear_price_scope_does_not_allow_manual_override(tail):
    report = check("售价：85元。" + tail + "；售价：105元", "105元")
    assert "价格" not in report["values"] and "价格" in report["conflicts"]
    assert report["amounts"][0]["kind"] == "uncertain"


@pytest.mark.parametrize(
    "other",
    [
        "此价不限会员",
        "会员免邮",
        "新客专享包邮",
        "满3件赠送杯套",
        "会员价：70元",
        "此价格无需领券",
        "会员专享客服",
        "该价格不需要领券",
        "原价：125元。此价仅限会员",
    ],
)
def test_other_benefits_or_negation_preserve_the_public_price(other):
    report = check("售价：85元。" + other, "85元")
    assert report["values"]["价格"] == "85.00" and not report["issues"]


def test_two_price_labels_with_scoped_note_use_the_right_occurrence():
    from app.domain import rules

    for prefix, suffix in [("", "；现价：105元"), ("现价：105元；", "")]:
        text = prefix + "售价：85元。以上价格仅限会员" + suffix
        item = Item(category="服饰", text=text)
        assert json.loads(rules(item))["价格"] == "105元"
        assert check(text, "105元")["values"]["价格"] == "105.00"
        assert "价格" not in check(text, "85元")["values"]
