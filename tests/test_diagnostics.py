import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.diagnostics import replay
from app.main import create_app


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    def unexpected(_):
        pytest.fail("归档回放不应触发推理")

    with TestClient(create_app(tmp_path_factory.mktemp("archive") / "db", unexpected)) as c:
        yield c
        assert c.get("/api/jobs").json() == []


@pytest.mark.parametrize("model", ["rules", "base", "adapter"])
@pytest.mark.parametrize("split", ["test", "challenge"])
@pytest.mark.parametrize("stage", ["raw", "validated"])
def test_reconcile_six_archives(client, model, split, stage):
    prefix = "challenge-" if split == "challenge" else ""
    saved = json.loads(Path(f"docs/results/{prefix}{model}.json").read_text())
    result = client.get(f"/api/diagnostics?split={split}&model={model}&stage={stage}").json()
    total = result["total"]
    metrics = saved["metrics"]
    counts = metrics["counts"]
    assert total["f1"] == metrics[stage]["f1"]
    assert total["gold"] == counts["gold"]
    assert total["correct"] == counts["correct" if stage == "raw" else "kept_correct"]
    assert total["predicted"] == counts["predicted" if stage == "raw" else "kept"]
    assert [r["id"] for r in result["samples"]] == [r["id"] for r in saved["rows"]]
    for key in ["correct", "wrong", "missing", "extra", "gold", "predicted"]:
        assert sum(f[key] for f in result["fields"]) == total[key]
    for key in ["correct", "wrong", "missing", "extra"]:
        assert (
            sum(d["result"] == key for r in result["samples"] for d in r["details"]) == total[key]
        )


def test_wrong_extra_and_missing_are_distinct():
    rows = [dict(id="1", gold={"品牌": "森", "价格": "99元"}, raw='{"价格":"9元","规格":null}')]
    assert replay(rows, "raw")["total"] == {
        "correct": 0,
        "wrong": 1,
        "extra": 1,
        "missing": 1,
        "gold": 2,
        "predicted": 2,
        "f1": 0,
    }


@pytest.mark.parametrize("raw", ["[]", "null", "{", '{"a":1,"a":2}'])
def test_parse_failures_are_visible(raw):
    result = replay([dict(id="bad", gold={"商品名称": "杯子"}, raw=raw)], "raw")
    assert result["samples"][0]["issues"]
    assert result["total"]["predicted"] == 0 and result["total"]["missing"] == 1


def test_empty_fields_no_denominator():
    assert replay([], "raw")["total"]["f1"] is None


@pytest.mark.parametrize("query", ["model=other", "split=train", "stage=published"])
def test_invalid_filters(client, query):
    assert client.get("/api/diagnostics?" + query).status_code == 422
