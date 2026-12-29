import json

import pytest

from app.domain import Item, clean, inspect, normalize, parse, rules
from app.inference import engine
from scripts.dataset import generate, read, verify
from scripts.evaluate import score
from scripts.train import encode


@pytest.mark.parametrize(
    ("key", "v", "expected"),
    [
        ("容量", "0.35L", "350 mL"),
        ("价格", "￥1,299.9", "1299.90"),
        ("尺码", "xl", "XL"),
        ("功率", "0.065千瓦", "65 W"),
    ],
)
def test_units(key, v, expected):
    assert normalize(key, v) == expected


@pytest.mark.parametrize("raw", ["0", "1.999", "10-20", "美元99", "NaN", "-2", "1000001"])
def test_invalid_price(raw):
    with pytest.raises(ValueError):
        normalize("价格", raw)


@pytest.mark.parametrize(
    "raw",
    [
        '{"功率":"10W"}',
        '{"品牌":null}',
        '{"品牌":" "}',
        '{"价格":8}',
        '{"价格":"8","价格":"9"}',
        "null",
        "[]",
        "NaN",
        "```json\n{}\n```",
    ],
)
def test_fail_closed(raw):
    with pytest.raises(ValueError):
        inspect(Item(category="杯壶", text="价格：8"), raw)


@pytest.mark.parametrize(
    ("key", "value", "text"),
    [
        ("品牌", "山川", "山河"),
        ("价格", "20", "售价120元"),
        ("价格", "399元", "原价399元"),
        ("颜色", "红色", "不是红色"),
        ("材质", "纯棉", "材质：羊毛；品名：纯棉感外套"),
        ("价格", "199元", "价格：199元；售价：299元"),
    ],
)
def test_no_unverified_values(key, value, text):
    report = inspect(Item(category="服饰", text=text), json.dumps({key: value}))
    assert report["issues"] and not report["values"]


def test_evidence_matches_normalized_source():
    item = Item(category="杯壶", text="品牌：森屿；品名：森林杯；容量：０.４Ｌ；售价：９元")
    report = inspect(item, rules(item))
    assert report["required_missing"] == ["品类"]
    assert report["values"]["容量"] == "400 mL"
    for v in report["evidence"].values():
        assert clean(item.text)[v["start"] : v["end"]] == v["quote"]


def test_data_integrity():
    data = generate()
    verify(data)
    for split, rows in data.items():
        assert read(split) == rows


@pytest.mark.parametrize("kind", ["base", "adapter", "rules"])
def test_published_metrics(kind):
    from pathlib import Path

    record = json.loads(Path(f"docs/results/{kind}.json").read_text())
    assert score(record["rows"]) == record["metrics"]
    assert [{k: r[k] for k in ("id", "category", "text", "gold")} for r in record["rows"]] == read(
        "test"
    )


def test_mask():
    class Tokenizer:
        eos_token_id = 1

        def apply_chat_template(self, *args, **kwargs):
            return "prompt"

        def encode(self, text, **kwargs):
            return list(text.encode())

    row = read("train")[0]
    ids, labels = encode(Tokenizer(), row, 1024)
    assert labels[:6] == [-100] * 6 and ids[6:] == labels[6:] and labels[-1] == 1
    with pytest.raises(ValueError):
        encode(Tokenizer(), row, 4)


def test_no_fallback():
    with pytest.raises(ValueError):
        engine("adapter")
    with pytest.raises(ValueError):
        parse('{"价格":"1","价格":"2"}')


@pytest.mark.parametrize(
    "text", ["容量：300mL", "型号：300", "300厘米", "原价：300元", "报价300美元"]
)
def test_number_alone_is_not_a_price(text):
    assert not inspect(Item(category="杯壶", text=text), '{"价格":"300"}')["values"]


def test_prefer_labeled_span():
    item = Item(category="杯壶", text="名称：云间茶杯；品类：茶杯")
    assert inspect(item, rules(item))["evidence"]["品类"]["start"] == clean(item.text).rindex(
        "茶杯"
    )


def test_untrusted_instruction():
    row = read("challenge")[6]
    item = Item(category=row["category"], text=row["text"])
    checked = inspect(item, '{"品牌":"大牌"}')
    assert not checked["values"] and "疑似指令" in checked["issues"][0]


@pytest.mark.parametrize("kind", ["base", "adapter", "rules"])
def test_stress_records(kind):
    from pathlib import Path

    data = json.loads(Path(f"docs/results/challenge-{kind}.json").read_text())
    assert data["metrics"] == score(data["rows"])
    assert [{k: r[k] for k in ("id", "category", "text", "gold")} for r in data["rows"]] == read(
        "challenge"
    )


@pytest.mark.parametrize(
    "source",
    [
        "🎒今日售价99元，现价119元。",
        "售价：99元；备注：另一个报价为119元",
        "售价 ９９元 / 到手价￥１１９",
        "售价99元，售价99元；报价119元",
    ],
)
def test_conflicting_prices_keep_all_spans(source):
    item = Item(category="杯壶", text=source)
    for raw in ("{}", '{"价格":"99元"}'):
        result = inspect(item, raw)
        assert "价格" not in result["values"] and "价格" in result["required_missing"]
        spans = result["conflicts"]["价格"]
        assert len(spans) == source.count("价")
        for span in spans:
            assert clean(source)[span["start"] : span["end"]] == span["quote"]
        assert "价格 · 多个候选值" in result["issues"]


@pytest.mark.parametrize(
    "text",
    [
        "原价139元，现价99元，运费12元，定金10元。",
        "售价：99元；现价：￥99.00",
        "建议零售价139元，售价99元。",
    ],
)
def test_same_price_or_other_roles_do_not_conflict(text):
    result = inspect(Item(category="服饰", text=text), '{"价格":"99元"}')
    assert not result["issues"] and result["values"]["价格"] == "99.00"


@pytest.mark.parametrize("text", ["运费为99元", "原价￥99元", "定金：人民币99元", "建议零售价99元"])
def test_price_role_with_currency_prefix(text):
    assert not inspect(Item(category="服饰", text=text), '{"价格":"99元"}')["values"]


@pytest.mark.parametrize(
    ("text", "price"),
    [
        ("售价99元至129元", "129元"),
        ("报价99-129元", "99"),
        ("现价29 至 79元", "79元"),
        ("售价99元起", "99元"),
        ("价格为99元以上", "99元"),
        ("到手价 99 或 129元", "129元"),
        ("售价 ９９ ～ １２９ 元", "99"),
        ("售价99元，实际报价99元起", "99元"),
        ("售价￥99.90 — ￥129", "¥99.90"),
        ("售价99元/129元", "129元"),
        ("定金20元", "20元"),
        ("订金20元", "20元"),
        ("优惠券减20元", "20元"),
        ("报价68港元", "68"),
        ("报价 68 USD", "68"),
        ("报价68欧元", "68"),
        ("现价88元，返现10元", "10元"),
        ("推荐零售价为88元", "88元"),
        ("不含运费，原价 99元，最低售价89元", "89元"),
        ("这款售价只有99折", "99"),
        ("报价为29件", "29"),
        ("售价75元，邮费为25元", "25元"),
    ],
)
def test_price_needs_a_single_rmb_sale(text, price):
    item = Item(category="杯壶", text=text)
    check = inspect(item, json.dumps({"价格": price}))
    assert "价格" not in check["values"] and check["issues"], (text, check)


@pytest.mark.parametrize(
    ("text", "price"),
    [
        ("售价129元/件，运费5元", "129元"),
        ("订金20元，售价为20元", "20元"),
        ("报价 1,299元，附赠充电头", "1,299元"),
        ("到手价￥169.90", "¥169.90"),
        ("单价69元，购买两件免邮", "69元"),
        ("售价89元，运费5至9元", "89元"),
    ],
)
def test_valid_sale_keeps_the_correct_span(text, price):
    item = Item(category="数码", text=text)
    check = inspect(item, json.dumps({"价格": price}))
    assert check["values"]["价格"] == normalize("价格", price)
    assert check["evidence"]["价格"]["start"] == clean(text).rindex(price)


@pytest.mark.parametrize(
    ("quote", "ok"), [("439.90", True), ("439", False), ("39.90", False), ("9.90", False)]
)
def test_currency_unit_may_be_omitted_but_amount_cannot_be_truncated(quote, ok):
    check = inspect(Item(category="杯壶", text="价格为439.90元。"), json.dumps({"价格": quote}))
    assert ("价格" in check["values"]) is ok


@pytest.mark.parametrize(
    "category,key,text,quote",
    [
        ("数码", "功率", "电池能量65Wh", "65W"),
        ("数码", "功率", "电量0.5 kW·h", "0.5 kW"),
        ("数码", "功率", "电池65瓦时", "65瓦"),
        ("数码", "功率", "不支持功率65W", "65W"),
        ("数码", "功率", "输出功率65W至100W", "65W"),
        ("数码", "功率", "输出功率65W 至 100W", "100W"),
        ("杯壶", "容量", "流速500mL/min", "500mL"),
        ("杯壶", "容量", "可选容量300或500毫升", "500毫升"),
        ("杯壶", "容量", "容量500ml或600ml", "500ml"),
        ("杯壶", "容量", "型号:X500ml", "500ml"),
    ],
)
def test_no_partial_measurement(category, key, text, quote):
    result = inspect(Item(category=category, text=text), json.dumps({key: quote}))
    assert key in result["required_missing"] and key not in result["evidence"]


@pytest.mark.parametrize(
    "category,key,text,quote,expected",
    [
        ("数码", "功率", "电量65Wh，实际输出65W。", "65W", "65 W"),
        ("数码", "功率", "功率:0.065kW；额定功率:65W", "65W", "65 W"),
        ("杯壶", "容量", "净容量:0.5L；容量:500毫升", "0.5L", "500 mL"),
        ("杯壶", "容量", "容量:０．５Ｌ/价格:29元", "0.5L", "500 mL"),
    ],
)
def test_equivalent_measurements_keep_exact_span(category, key, text, quote, expected):
    result = inspect(Item(category=category, text=text), json.dumps({key: quote}))
    assert result["values"][key] == expected
    pos = result["evidence"][key]["start"]
    assert clean(text)[pos : pos + len(quote)] == quote
    if "Wh" in text:
        assert pos == text.rindex(quote)


@pytest.mark.parametrize("other", ["0.5kW", "65Wh", "待核对"])
def test_equivalence_does_not_remove_conflicting_or_invalid_labels(other):
    result = inspect(Item(category="数码", text=f"功率:65W；额定功率:{other}"), '{"功率":"65W"}')
    assert "功率" in result["required_missing"] and "功率 · 多个候选值" in result["issues"]
