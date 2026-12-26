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
