import json
from pathlib import Path

import pytest

from app.domain import Item, clean, review_candidates, review_fields, rules
from app.inference import Hybrid
from scripts.unit_prices import ARMS, MODES, cases, score_cases


def test_controlled_inputs():
    rows = cases()
    assert len(rows) == len({r["id"] for r in rows}) == len({r["text"] for r in rows}) == 48
    previous = [f.read_text() for f in Path("data").glob("*.jsonl") if f.stem != "unit_prices"]
    for i in range(0, 48, 4):
        basic, unit, bulk, limited = rows[i : i + 4]
        assert [r["target"] for r in rows[i : i + 4]] == [basic["target"]] * 2 + [None] * 2
        assert all(r["text"].startswith(basic["text"]) for r in rows[i : i + 4])
        assert limited["text"].startswith(unit["text"])
        name = basic["text"].split("；")[0].split("：")[1]
        assert all(name not in src for src in previous)


@pytest.mark.parametrize("suffix", ["/件", " ／台", "每只", "一个", "每件", "一台", "/个"])
def test_single_unit_preserves_money_span(suffix):
    item = Item(category="数码", text="商品名称：💡桌灯；品类：灯；功率：9W；售价：８９元" + suffix)
    assert Hybrid.decision(item)[0] == "rules"
    assert json.loads(rules(item))["价格"] == "89元"
    for value in ["89元", "89元" + suffix]:
        checked = review_candidates(item, json.dumps({"价格": value}))
        assert checked["values"]["价格"] == "89.00"
        span = checked["evidence"]["价格"]
        assert span["quote"] == clean(item.text)[span["start"] : span["end"]] == "89元"
    assert "价格" not in review_candidates(item, '{"价格":"89元/台套"}')["values"]
    assert "价格" not in review_fields(item, json.dumps({"价格": "89元" + suffix}))["values"]


@pytest.mark.parametrize(
    "suffix",
    [
        "/台起",
        "/件左右",
        "每件（会员价）",
        "每台。此价仅限会员",
        "/件，三件起订",
        "/件；此价需领券",
        "/件，2件起售",
        "/个，每单两件起购",
        "每个？",
        "/个待确认",
        "两件",
        "每公斤",
        "/千克",
        "一斤",
        "/斤",
        "（三台装）",
        "3件套",
        "/2件",
        "/100g",
        "/件至120元",
        "一件；这个价格仅新客",
        "/套",
        "一箱",
    ],
)
def test_non_unit_or_qualified_quote_never_authorizes_manual_sale(suffix):
    for sep in ("", "："):
        item = Item(
            category="数码", text=f"商品名称：💡桌灯；品类：灯；功率：9W；售价{sep}89元{suffix}"
        )
        report = review_fields(item, '{"价格":"89元"}')
        assert not report["values"] and report["amounts"][0]["kind"] != "offer"
        assert Hybrid.decision(item)[0] == "adapter"
        assert (
            "价格" not in review_candidates(item, json.dumps({"价格": "89元" + suffix}))["values"]
        )


def test_repair_needs_unique_matching_unit_and_price():
    for text in [
        "售价89元/台",
        "售价89元，包装每件",
        "售价89元/件；现价96元",
        "售价89元/件；赠品：另一款",
    ]:
        item = Item(category="数码", text=text)
        assert "价格" not in review_candidates(item, '{"价格":"89元每件"}')["values"]
    row = Item(category="数码", text="售价89元/件")
    with pytest.raises(ValueError):
        review_candidates(row, '{"价格":"89元/件","价格":"89元/件"}')


@pytest.mark.parametrize("name", ARMS)
def test_frozen_unit_price_experiment(name):
    archive = json.loads(Path("docs/results/unit-prices", name + ".json").read_text())
    assert (archive["model"], archive["adapter"]) == (name, ARMS[name])
    rows = cases()
    for row, pred in zip(rows, archive["predictions"], strict=True):
        assert all(row[k] == pred[k] for k in ("id", "text", "category"))
    replay = score_cases(archive, rows, MODES)
    assert replay["summary"]["raw"] == archive["summary"]["raw"]
    assert replay["summary"]["unsafe"] == []
    from app.price_terms import aggregate

    assert aggregate(archive["details"], MODES) == archive["summary"]
    assert len(archive["summary"]["unsafe"]) == {"rules": 0, "varied": 6, "mention": 5}[name]
    assert replay["summary"]["ready"] == dict(
        plain=6 if name == "rules" else 12,
        unit={"rules": 6, "varied": 11, "mention": 12}[name],
        bulk=0,
        restricted=0,
    )
