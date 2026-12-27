import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.forms import FORMS, compare, report
from app.main import create_app
from scripts.dataset import read, verify
from scripts.evaluate import score


def test_forms_replay(tmp_path):
    rows = read("forms")
    verify({s: read(s) for s in ("train", "validation", "test", "forms")})
    assert len(rows) == 36
    with TestClient(create_app(tmp_path / "db", kind="rules")) as client:
        data = client.get("/api/forms").json()
        assert client.get("/api/jobs").json() == []
    for model in ("rules", "base", "adapter", "hybrid"):
        result = data[model]
        saved = json.loads(Path(f"docs/results/forms-{model}.json").read_text())
        assert [
            {k: r[k] for k in ("id", "text", "category", "gold")} for r in saved["rows"]
        ] == rows
        assert saved["metrics"] == score(saved["rows"])
        assert result["total"]["f1"] == saved["metrics"]["raw"]["f1"]
        assert result["fields"] == 72 and len(result["products"]) == 12
        for form in FORMS:
            subset = [r for r in saved["rows"] if r["id"].endswith("-" + form)]
            assert result["by_form"][form]["f1"] == score(subset)["raw"]["f1"]
    assert data["adapter"]["stable"] == 13
    assert data["rules"]["stable"] == 0


def test_stable_field_is_not_exact_match():
    rows = [
        dict(id="x-" + k, text=k, category="杯壶", gold={"品牌": "青"}, raw='{"品牌":"青"}')
        for k in FORMS
    ]
    assert compare(rows)["exact"] == 1
    rows[0]["raw"] = '{"品牌":"青","价格":"1元"}'
    assert compare(rows)["exact"] == 0 and compare(rows)["stable"] == 1
    rows[1]["raw"] = "{"
    assert compare(rows)["stable"] == 0
    for bad in (
        [],
        rows[1:],
        rows + rows,
        rows[:2] + [dict(rows[2], gold={"品牌": "吉"})],
        rows[:2] + [dict(rows[2], text=rows[0]["text"])],
    ):
        with pytest.raises(ValueError):
            compare(bad)


def test_mismatched_input_rejected(tmp_path):
    data = json.loads(Path("docs/results/forms-rules.json").read_text())
    (tmp_path / "forms-rules.json").write_text(json.dumps(data))
    data["rows"][0]["text"] += "X"
    (tmp_path / "forms-base.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="相同样本"):
        report(tmp_path)


@pytest.mark.parametrize("split", ["test", "challenge", "forms"])
def test_hybrid_archives_match_recomputed_routes(split):
    from app.domain import Item, rules
    from app.inference import Hybrid

    saved = json.loads(Path(f"docs/results/{split}-hybrid.json").read_text())
    assert score(saved["rows"]) == saved["metrics"]
    assert len(saved["rows"]) == len(read(split))
    for source, entry in zip(read(split), saved["rows"], strict=True):
        assert all(source[k] == entry[k] for k in source)
        item = Item(category=source["category"], text=source["text"])
        route, _ = Hybrid(None).select(item)
        assert route == entry["route"]
        if route == "rules":
            assert entry["raw"] == rules(item)


@pytest.mark.parametrize(
    "suffix",
    [
        "；自由补充",
        "；售价：88元",
        "；原价：599元",
        "；品牌：未知",
        "；品牌：甲；品牌：甲",
        "；备注：新",
        "；材质：钢，颜色红",
        "；材质：钢:红",
        "；颜色：" + "蓝" * 181,
    ],
)
def test_incomplete_or_ambiguous_tags_use_adapter(suffix):
    from app.domain import Item
    from app.inference import Hybrid

    text = "品名：青杯；类别：水杯；容量：500ml；售价：88元"
    infer = Hybrid(lambda _: "adapter")
    assert infer(Item(category="杯壶", text=text + suffix)) == "adapter"
    assert infer(Item(category="杯壶", text=text.split("；售价")[0])) == "adapter"
    assert infer(Item(category="杯壶", text=text + "起")) == "adapter"
    assert json.loads(infer(Item(category="杯壶", text=text)))["价格"] == "88元"
