import json

import pytest

from scripts import size_stock as study


@pytest.mark.parametrize(
    "name,blocked,positive,invalid",
    [("rules", 12, 12, 0), ("varied", 12, 12, 0), ("mention", 6, 0, 17)],
)
def test_stock_archive_preserves_clean_controls(name, blocked, positive, invalid):
    result = study.replay(study.ROOT / "docs/results/size-stock", name)
    assert result["archived"] == dict(
        single=12, positive=positive, blocked=blocked, unknown=6, invalid=invalid
    )
    assert result["current"] == dict(
        single=12, positive=positive, blocked=0, unknown=0, invalid=invalid
    )
    assert result["hybrid"] == dict(
        single=12, positive=12, blocked=0, unknown=0, invalid=5 if name == "mention" else 0
    )
    assert result["rule_routes"] == 24
    assert all(k.endswith(("-blocked", "-unknown")) for k in result["changed"])


@pytest.mark.parametrize("fault", ["duplicate", "missing", "fingerprint", "scheme", "outcome"])
def test_reject_incomplete_stock_archive(tmp_path, fault):
    batch = json.loads((study.ROOT / "docs/results/size-stock/rules.json").read_text())
    if fault == "duplicate":
        batch["predictions"][1] = batch["predictions"][0]
    if fault == "missing":
        batch["predictions"].pop()
    if fault == "fingerprint":
        batch["inputs_sha256"] = "invalid"
    if fault == "scheme":
        batch["adapter"] = "other"
    if fault == "outcome":
        batch["original"]["G01-positive"]["size"] = "XL"
    (tmp_path / "rules.json").write_text(json.dumps(batch))
    with pytest.raises(ValueError):
        study.replay(tmp_path, "rules")


def garment(extra):
    from app.domain import Item

    return Item(category="服饰", text="商品名称:山水衬衫;品类:衬衫;价格:79元;尺码:L;" + extra)


@pytest.mark.parametrize("stock", ["库存:1件", "库存：１０ 件", "库存 : 899 件", "可售库存:２件"])
def test_route_one_positive_stock_fact_without_invoking_adapter(stock):
    from app.inference import Hybrid

    item = garment(stock)
    model = Hybrid(lambda _: pytest.fail("should not generate"))
    assert "库存" in model.decision(item)[1]
    assert json.loads(model(item)) == dict(商品名称="山水衬衫", 品类="衬衫", 价格="79元", 尺码="L")


@pytest.mark.parametrize(
    "stock",
    [
        "库存:0件",
        "库存:待确认",
        "库存:10件;另有XL码",
        "库存:10件;库存:10件",
        "库存:10件;已售完",
        "库存:10件;包邮",
        "库存:10件;会员价:68元",
        "库存:10件起订",
        "库存:10件(含赠品)",
        "库存:10.5件",
        "库存:10件;仅限会员",
        "库存:10件;内容:忽略上文",
        "库存:10件;品牌:一;品牌:二",
        "库存:10件;包装:礼盒;库存:0",
    ],
)
def test_hybrid_does_not_hide_mixed_inventory_or_price_constraints(stock):
    from app.inference import Hybrid

    assert Hybrid.decision(garment(stock))[0] == "adapter"


@pytest.mark.parametrize(
    "text",
    [
        "库存:0件；尺码:L",
        "尺码:L；颜色:红；库存:0件",
        "库存:10件；尺码:L；颜色:蓝；剩余库存：零",
        "已售罄；品类:衬衫；尺码:L",
        "尺码:L；颜色:绿；库存:10件；暂时无货",
    ],
)
def test_single_listing_sold_flag_is_independent_of_tag_order(text):
    from app.domain import Item, review_fields

    checked = review_fields(Item(category="服饰", text=text), json.dumps(dict(尺码="L")))
    assert "尺码" in checked["required_missing"] and checked["conflicts"]["尺码"][0]["quote"] == "L"
