import json

import pytest

from app.domain import Item, clean, inspect, review_candidates, rules, tagged
from app.inference import Hybrid
from scripts.dataset import read


@pytest.mark.parametrize("case", ["U02", "U14", "U23"])
def test_supplier_labels_and_positions(case):
    row = next(r for r in read("unseen") if r["id"] == case)
    item = Item(category=row["category"], text=row["text"])
    output = rules(item)
    assert json.loads(output) == row["gold"]
    report = inspect(item, output)
    assert not report["issues"] and not report["required_missing"]
    for key, span in report["evidence"].items():
        assert clean(item.text)[span["start"] : span["end"]] == row["gold"][key]
    assert report["evidence"]["品类"]["start"] == clean(item.text).index("类别:") + 3
    route, _ = Hybrid(None).select(item)
    assert route == ("adapter" if case == "U14" else "rules")


def test_separators_do_not_split_a_size_or_model():
    item = Item(
        category="服饰", text="名称：风衣外套／品类：风衣 / 尺码：165/88A / 型号：A/B / 售价：59元"
    )
    result = review_candidates(item, '{"名称":"风衣外套","品类":"风衣","售价":"59元"}')
    assert result["values"]["价格"] == "59.00"
    assert result["evidence"]["品类"]["start"] == clean(item.text).rindex("风衣")
    pairs = tagged(item.text)
    assert pairs["尺码"] == ["165/88A"] and pairs["型号"] == ["A/B"]
    assert tagged("商品卖点：支持 HD / USB 及 https://a.b/c") == {
        "商品卖点": ["支持 HD / USB 及 https://a.b/c"]
    }
    with pytest.raises(ValueError):
        review_candidates(item, '{"现价":"59元"}')


@pytest.mark.parametrize("extra", ["119元", "报价：119元", "现价:119元"])
def test_separators_do_not_hide_ambiguous_price(extra):
    item = Item(
        category="服饰", text="品名:星雨衬衣 / 类别:衬衣 / 尺码:165/88A / 价格:99元 / " + extra
    )
    report = inspect(item, '{"价格":"99元"}')
    assert "价格" in report["conflicts"] and "价格" in report["required_missing"]
    assert Hybrid(None).select(item)[0] == "adapter"
