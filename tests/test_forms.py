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
    for model in ("rules", "base", "adapter"):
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
