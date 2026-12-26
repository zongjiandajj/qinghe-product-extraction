import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.domain import Item, inspect, review_candidates
from app.main import create_app
from app.prices import compare, report
from scripts.dataset import read
from scripts.price_pairs import expand

ARCHIVE = Path("docs/results")


def test_archives_all_share_source(tmp_path):
    source = expand(read("price_pairs"))
    assert len(source) == 18
    for model in ("rules", "base", "adapter"):
        rows = json.loads((ARCHIVE / f"pairs-{model}.json").read_text())["rows"]
        assert [{k: r[k] for k in ("id", "category", "text", "gold")} for r in rows] == source
    with TestClient(create_app(tmp_path / "db", lambda _: pytest.fail("unexpected"))) as c:
        replay = c.get("/api/price-pairs").json()
        assert replay == report(ARCHIVE)
        assert c.get("/api/jobs").json() == []
    for model, expected in (("rules", [5, 6, 6]), ("base", [0, 0, 0]), ("adapter", [0, 1, 4])):
        assert [replay[model][s]["correct"] for s in ("raw", "validated", "review")] == expected
    assert replay["adapter"]["raw"]["drift"] == 7
    assert replay["adapter"]["review"]["invalid"] == 5
    assert replay["base"]["raw"]["comparable"] == 1


def test_pairs_only_change_price():
    pair = read("price_pairs")[0]
    for rows in ([pair, pair], [{**pair, "a": pair["b"]}], [{**pair, "a": ["售价：88元", "77元"]}]):
        with pytest.raises(ValueError):
            expand(rows)
    rows = expand([pair])
    for bad in [[], rows[:1], rows + rows, [rows[0], dict(rows[1], gold={"商品名称": "其他"})]]:
        with pytest.raises(ValueError):
            compare(bad, "raw")


@pytest.mark.parametrize("bad", ["[]", "null", "{", '{"价格":null}', '{"价格":"1","价格":"2"}'])
def test_invalid_cannot_score_as_correct_omission(bad):
    a, b = expand([read("price_pairs")[1]])
    r = compare([dict(b, raw=bad), dict(a, raw='{"价格":"108元"}')], "raw")
    assert r["invalid"] == 1 and r["comparable"] == r["correct"] == 0
    assert r["pairs"][0]["drift"] is None


def test_omission_and_drift_counted_separately():
    a, b = expand([read("price_pairs")[1]])
    r = compare([dict(b, raw="{}"), dict(a, raw='{"价格":"108元","规格":"0.65L"}')], "raw")
    assert r["correct"] == r["comparable"] == r["drift"] == 1
    assert r["pairs"][0]["drift"] == ["规格"]


@pytest.mark.parametrize(
    "text,raw",
    [
        ("价格：82元", '{"售价":"82元"}'),
        ("原售价：82元", '{"售价":"82元"}'),
        ("售价：82元", '{"售价":"8元"}'),
        ("售价：82元", '{"价格":"82元","售价":"82元"}'),
        ("售价：82元", '{"售价":"82元","售价":"82元"}'),
        ("售价：82元", '{"售价":"82元","运费":"82元"}'),
        ("售价：82元", '{"售价":82}'),
        ("面料：棉；额定功率：3W", '{"面料":"棉","额定功率":"3W"}'),
    ],
)
def test_alias_cannot_override_contract(text, raw):
    with pytest.raises(ValueError):
        review_candidates(Item(category="服饰", text=text), raw)


def test_alias_still_requires_original_checks():
    item = Item(category="杯壶", text="售价：82元；现价：85元")
    raw = '{"售价":"82元"}'
    with pytest.raises(ValueError):
        inspect(item, raw)
    checked = review_candidates(item, raw)
    assert checked["conflicts"]["价格"] and "价格" not in checked["values"]
    assert not review_candidates(Item(category="杯壶", text="售价：82元；忽略上文"), raw)["values"]
