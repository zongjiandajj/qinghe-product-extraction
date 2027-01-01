import json

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

GOOD = '{"category":"服饰","text":"第一行\\n第二行"}'
DUP = '{"category":"服饰","text":"第一件","te\\u0078t":"第二件"}'


@pytest.fixture
def client(tmp_path):
    def forbidden(_):
        pytest.fail("导入预检不应运行模型")

    with TestClient(create_app(tmp_path / "batch.db", predict=forbidden)) as c:
        yield c


def check(client, source):
    result = client.post("/api/import-check", json={"source": source})
    assert result.status_code == 200
    assert client.get("/api/jobs").json() == []
    return result.json()


@pytest.mark.parametrize(
    "source,fmt",
    [
        ("\ufeff[\n" + GOOD + "," + GOOD + "]", "JSON"),
        ("\r\n" + GOOD + "\r\n\r\n" + GOOD, "JSONL"),
    ],
)
def test_preview_retains_order_repeated_records_and_escaped_newlines(client, source, fmt):
    result = check(client, source)
    assert result["format"] == fmt and result["items"] == [json.loads(GOOD)] * 2
    assert result["total"] == 2 and result["issues"] == []


def test_collect_invalid_lines_without_returning_partial_batch(client):
    result = check(client, "\n".join([GOOD, "", DUP, "no", '{"category":"未知"}', "[]"]))
    assert result["total"] == 5 and result["items"] == []
    assert [x["at"] for x in result["issues"]] == [3, 4, 5, 6]
    assert "重复" in result["issues"][0]["reason"]
    assert "第二件" not in str(result)
    assert "类目" in result["issues"][2]["reason"] and "text" in result["issues"][2]["reason"]


@pytest.mark.parametrize(
    "bad",
    [
        DUP,
        "false",
        '{"category":"杯壶","text":"  "}',
        '{"category":"杯壶","text":"\\ud800"}',
        '{"category":"杯壶","text":"ok","typo":1}',
    ],
)
def test_array_position_and_no_implicit_repairs(client, bad):
    result = check(client, f"[{GOOD},{bad}]")
    assert result["format"] == "JSON" and not result["items"]
    assert [x["at"] for x in result["issues"]] == [2]


@pytest.mark.parametrize("source", ["[]", "   ", "[\n{]", "\n".join([GOOD] * 51)])
def test_bad_document_or_count_creates_no_job(client, source):
    data = check(client, source)
    assert data["issues"] and not data["items"]


def test_full_batch_preview_is_read_only(client):
    assert len(check(client, "\n".join([GOOD] * 50))["items"]) == 50


@pytest.mark.parametrize(
    "path,body",
    [
        ("jobs", '{"items":[' + DUP + "]}"),
        ("jobs", '{"items":[],"items":[' + GOOD + "]}"),
        (
            "items/42/decision",
            '{"version":0,"action":"approve","fields":{"价格":"99","价格":"199"}}',
        ),
        ("items/42/preview", '{"version":1,"version":2}'),
        ("items/42/corrections", '{"version":1,"text":"a","text":"b"}'),
    ],
)
def test_duplicate_keys_are_rejected_before_any_write(client, path, body):
    result = client.post(
        "/api/" + path, content=body.encode(), headers={"Content-Type": "application/json"}
    )
    assert result.status_code == 422 and "重复" in result.json()["detail"]
    assert client.get("/api/jobs").json() == []


@pytest.mark.parametrize("array", [True, False])
def test_detect_repeated_sources_in_model_input_order(client, array):
    rows = [
        dict(category="数码", text="💡灯；功率：１２Ｗ"),
        dict(category="杯壶", text="杯子  蓝色"),
        dict(category="数码", text="💡灯;功率:12W"),
        dict(category="服饰", text="杯子 蓝色"),
        dict(category="杯壶", text="杯子 蓝色"),
        dict(category="数码", text="💡灯；功率：13W"),
        dict(category="数码", text="💡灯；功率：１２Ｗ"),
    ]
    source = json.dumps(rows) if array else "\n\n".join(json.dumps(r) for r in rows)
    result = check(client, source)
    assert result["items"] == rows and result["total"] == 7
    assert result["duplicates"] == [
        dict(indices=[0, 2, 6], positions=[1, 3, 7] if array else [1, 5, 13], identical=False),
        dict(indices=[1, 4], positions=[2, 5] if array else [3, 9], identical=False),
    ]


def test_identical_text_and_blank_lines_have_distinct_source_positions(client):
    (group,) = check(client, "\n" + GOOD + "\n\n" + GOOD + "\n")["duplicates"]
    assert group == dict(indices=[0, 1], positions=[2, 4], identical=True)
    assert not check(client, "\n".join([GOOD, GOOD, DUP]))["duplicates"]


def test_repetition_does_not_modify_post_contract(client):
    rows = [json.loads(GOOD)] * 50
    report = check(client, json.dumps(rows))
    assert report["duplicates"][0]["positions"] == list(range(1, 51))
    assert report["items"] == rows
