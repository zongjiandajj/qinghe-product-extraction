import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.domain import Item, rules
from app.main import create_app
from app.store import Conflict, Store

examples = json.loads(Path("examples/products.json").read_text())


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "test.db", kind="rules")) as c:
        yield c


def submit(client, rows, token="batch1"):
    response = client.post("/api/jobs", json={"items": rows}, headers={"Idempotency-Key": token})
    assert response.status_code == 202
    return response.json()["id"]


def wait(client, job):
    for _ in range(150):
        r = client.get("/api/jobs/" + job).json()
        if r["finished"] == r["total"]:
            return r["items"]
        time.sleep(0.02)
    raise TimeoutError


def decision(client, r, act="approve", **kwargs):
    return client.post(
        f"/api/items/{r['id']}/decision", json={"action": act, "version": r["version"], **kwargs}
    )


def quotes(row):
    return {k: v["quote"] for k, v in row["report"]["evidence"].items()}


def test_batch_review(client):
    job = submit(client, examples)
    export = "/api/jobs/" + job + "/export"
    a, b, c = wait(client, job)
    assert client.get(export).status_code == 409
    assert decision(client, a, fields={**quotes(a), "品牌": "虚构"}).status_code == 422
    assert decision(client, a, fields=quotes(a)).status_code == 200
    assert decision(client, a, fields=quotes(a)).status_code == 409
    assert decision(client, b, fields=quotes(b)).status_code == 422
    assert decision(client, b, "reject", note="缺价格").is_success
    assert decision(client, c, fields={**quotes(c), "价格": "99元"}).status_code == 422
    rows = client.get(export).json()
    assert len(rows) == 1 and rows[0]["价格"] == "129.00" and rows[0]["容量"] == "480 mL"
    assert client.get(export + "?format=csv").content.startswith(b"\xef\xbb\xbf")
    assert client.get("/api/jobs").json()[0]["approved"] == 1
    assert client.get(f"/api/items/{b['id']}/events").json()[-1]["detail"]["note"] == "缺价格"


def test_idempotency(client):
    with ThreadPoolExecutor(6) as pool:
        ids = list(pool.map(lambda _: submit(client, examples), range(12)))
    assert len(set(ids)) == 1 and len(client.get("/api/jobs").json()) == 1
    assert (
        client.post(
            "/api/jobs", json={"items": examples[:1]}, headers={"Idempotency-Key": "batch1"}
        ).status_code
        == 409
    )


def test_competing_approvals(client):
    a = wait(client, submit(client, examples[:1]))[0]
    with ThreadPoolExecutor(2) as pool:
        statuses = list(
            pool.map(lambda _: decision(client, a, fields=quotes(a)).status_code, range(2))
        )
    assert sorted(statuses) == [200, 409]


@pytest.mark.parametrize(
    "items",
    [
        [],
        examples * 17,
        [{"text": " ", "category": "杯壶"}],
        [{"text": "x", "category": "美妆"}],
        [{"text": "a" * 2401, "category": "数码"}],
    ],
)
def test_bad_input(client, items):
    assert client.post("/api/jobs", json={"items": items}).status_code == 422


def test_export_formula(client):
    item = {"category": "服饰", "text": "名称：=1+2；品类：衬衫；尺码：s；价格：9"}
    job = submit(client, [item])
    row = wait(client, job)[0]
    decision(client, row, fields=quotes(row))
    assert "'=1+2" in client.get(f"/api/jobs/{job}/export?format=csv").text


def test_failure_retry(tmp_path):
    answers = iter(["{", None])

    def infer(item):
        data = next(answers)
        return data or rules(item)

    with TestClient(create_app(tmp_path / "test.db", infer, "base")) as c:
        job = submit(c, examples[:1])
        row = wait(c, job)[0]
        assert row["status"] == "failed"
        assert decision(c, row, "retry").is_success
        retry = wait(c, job)[0]
        assert retry["attempts"] == 2 and retry["status"] == "review"
        assert decision(c, retry, "retry").status_code == 409


def test_attempt_limit(tmp_path):
    def fail(_):
        raise RuntimeError("secret")

    with TestClient(create_app(tmp_path / "test.db", fail, "base")) as c:
        job = submit(c, examples[:1])
        for attempt in range(1, 4):
            row = wait(c, job)[0]
            assert "secret" not in row["error"]
            assert decision(c, row, "retry").status_code == (200 if attempt < 3 else 409)
        assert decision(c, row, fields=json.loads(rules(Item(**examples[0])))).is_success


def test_recover(tmp_path):
    store = Store(tmp_path / "test.db")
    store.start()
    job = store.submit([Item(**examples[0])], "first")
    store.claim("base")
    store.start()
    row = store.get(job)["items"][0]
    assert row["status"] == "failed"
    assert store.history(row["id"])[0]["kind"] == "interrupted"


def test_backpressure(tmp_path):
    store = Store(tmp_path / "test.db")
    store.start()
    for i in range(4):
        store.submit([Item(**examples[0])] * 50, str(i))
    with pytest.raises(Conflict):
        store.submit([Item(**examples[0])], "overflow")


def test_endpoints(client):
    assert client.get("/health").json()["engine"] == "rules"
    assert client.get("/api/jobs/unknown").status_code == 404
    assert len(client.get("/api/config").json()["schemas"]) == 3
    assert client.get("/api/benchmarks").is_success
    assert client.get("/openapi.json").is_success


def test_narrative_conflict_blocks_manual_approval(client):
    text = "名称：松叶杯；品类：水杯；容量：400ml；备注：售价99元，现价119元"
    job = submit(client, [{"category": "杯壶", "text": text}])
    row = wait(client, job)[0]
    assert len(row["report"]["conflicts"]["价格"]) == 2
    for price in ("99元", "119元"):
        response = decision(client, row, fields={**quotes(row), "价格": price})
        assert response.status_code == 422 and "多个候选值" in response.text
    assert client.get("/api/jobs/" + job + "/export").status_code == 409
    assert decision(client, row, "reject", note="请供应商核对两处售价").is_success


@pytest.mark.parametrize("bad", [None, {"价格": "9元"}, b"{}", "\ud800", "x" * 65537])
def test_invalid_model_payload_does_not_strand_batch(tmp_path, bad):
    store = Store(tmp_path / "queue.db")
    store.start()
    job = store.submit([Item(**examples[0])] * 2, "isolation")
    assert store.process(lambda _: bad, "adapter")
    assert store.process(rules, "rules")
    first, second = store.get(job)["items"]
    assert first["status"] == "failed" and first["raw"] is None
    assert first["error"] and first["report"]["required_missing"]
    assert store.history(first["id"])[0]["detail"]["raw"] is None
    assert second["status"] == "review" and second["report"]["values"]["价格"] == "129.00"
    store.decide(first["id"], first["version"], "retry", {}, "")
    assert store.process(rules, "rules")
    assert store.get(job)["items"][0]["status"] == "review"


def preview(client, row, fields):
    return client.post(
        f"/api/items/{row['id']}/preview", json={"version": row["version"], "fields": fields}
    )


def test_preview_is_read_only_and_approval_rechecks(client):
    job = submit(client, examples[:1])
    row = wait(client, job)[0]
    old = client.get(f"/api/items/{row['id']}/events").json()
    revised = quotes(row)
    revised.pop("品牌")
    result = preview(client, row, revised).json()
    assert result["approvable"] and result["report"]["values"]["容量"] == "480 mL"
    assert result["changes"] == [{"field": "品牌", "before": "森屿", "after": None}]
    assert client.get(f"/api/items/{row['id']}/events").json() == old
    assert client.get(f"/api/jobs/{job}/export").status_code == 409
    assert client.get(f"/api/jobs/{job}").json()["items"][0] == row
    assert decision(client, row, fields={**revised, "价格": "999元"}).status_code == 422
    assert decision(client, row, fields=revised).is_success
    assert preview(client, row, revised).status_code == 409
    signed = client.get(f"/api/items/{row['id']}/events").json()[-1]
    assert signed["detail"]["changes"] == result["changes"]
    assert client.get(f"/api/jobs/{job}").json()["items"][0]["record"] == result["report"]


def test_preview_does_not_clear_conflicts(client):
    row = wait(client, submit(client, examples[2:]))[0]
    result = preview(client, row, {**quotes(row), "价格": "99元"}).json()
    assert not result["approvable"] and "价格" in result["report"]["required_missing"]
    assert len(result["report"]["conflicts"]["价格"]) == 2
    assert preview(client, row, {"错字段": "99元"}).status_code == 422
    assert preview(client, dict(row, id=999), {}).status_code == 404


def test_manual_recovery_preview_after_failure(tmp_path):
    with TestClient(create_app(tmp_path / "test.db", lambda _: "{", "adapter")) as c:
        row = wait(c, submit(c, examples[:1]))[0]
        assert row["status"] == "failed"
        data = json.loads(rules(Item(**examples[0])))
        result = preview(c, row, data).json()
        assert result["approvable"] and len(result["changes"]) == len(data)
        assert all(d["before"] is None for d in result["changes"])
        assert decision(c, row, "retry").is_success
        assert preview(c, row, data).status_code == 409


def test_alias_review_keeps_source_and_needs_explicit_approval(tmp_path):
    item = dict(
        category="杯壶", text="品名：晨桥随行杯；品类：随行杯；容量：470毫升；运费：9元；售价：82元"
    )
    raw = '{"商品名称":"晨桥随行杯","品类":"随行杯","容量":"470毫升","售价":"82元"}'
    with TestClient(create_app(tmp_path / "db", lambda _: raw)) as c:
        job = submit(c, [item])
        row = wait(c, job)[0]
        assert row["status"] == "review" and row["raw"] == raw
        assert row["report"]["aliases"] == {"售价": "价格"}
        assert quotes(row)["价格"] == "82元"
        assert c.get(f"/api/jobs/{job}/export").status_code == 409
        assert decision(c, row, fields=json.loads(raw)).status_code == 422
        assert decision(c, row, fields=quotes(row)).is_success
        event = c.get(f"/api/items/{row['id']}/events").json()[0]
        assert event["detail"]["aliases"] == {"售价": "价格"} and event["detail"]["raw"] == raw


@pytest.mark.parametrize("late_output", ["{}", None])
def test_late_generation_cannot_replace_recovered_approval(tmp_path, late_output):
    from threading import Event

    store = Store(tmp_path / "items.db")
    store.start()
    first = Item(**examples[0])
    job = store.submit([first], "lease")
    entered, finish = Event(), Event()

    def slow(_):
        entered.set()
        assert finish.wait(5)
        return late_output

    with ThreadPoolExecutor(1) as pool:
        stale = pool.submit(store.process, slow, "adapter")
        try:
            assert entered.wait(5)
            replacement = Store(store.path)
            replacement.start()
            row = replacement.get(job)["items"][0]
            assert row["status"] == "failed"
            replacement.decide(row["id"], row["version"], "retry", {}, "")
            replacement.process(rules, "rules")
            row = replacement.get(job)["items"][0]
            replacement.decide(row["id"], row["version"], "approve", quotes(row), "")
            expected = replacement.get(job)
            assert expected["items"][0]["status"] == "approved"
        finally:
            finish.set()
        stale.result()
    assert store.get(job) == expected
    assert [e["kind"] for e in store.history(row["id"])] == [
        "interrupted",
        "retry",
        "review",
        "approve",
    ]


def test_job_history_cursor_survives_ties_and_new_jobs(tmp_path):
    path = tmp_path / "history.db"
    db = Store(path)
    db.start()
    text = Item(**examples[0])
    jobs = [db.submit([text], f"bulk-{i}") for i in range(105)]
    with db.connect(True) as c:
        c.execute("UPDATE jobs SET created=100")
        c.execute("UPDATE items SET status='review'")
    with TestClient(create_app(path, kind="rules")) as c:
        assert len(c.get("/api/jobs").json()) == 100
        seen = []
        query = {"limit": 17}
        while True:
            data = c.get("/api/job-history", params=query).raise_for_status().json()
            seen.extend(row["id"] for row in data["rows"])
            if not data["next"]:
                break
            if len(seen) == 17:
                submit(c, examples)
            query["after"] = data["next"]
        assert seen == sorted(jobs, reverse=True)
        for params in ({"limit": 0}, {"limit": 101}, {"state": "bad"}, {"q": "x" * 101}):
            assert c.get("/api/job-history", params=params).status_code == 422
        assert c.get("/api/job-history", params={"after": "0" * 32}).status_code == 404


def test_history_matches_same_item_and_counts_whole_batch(client):
    special = dict(category="数码", text="品名：星河U盘；备注：折扣5%_A")
    job = submit(client, [*examples, special])
    a, b, c, d = wait(client, job)
    assert decision(client, a, fields=quotes(a)).is_success
    assert decision(client, b, "reject", note="退回").is_success

    def rows(**params):
        return client.get("/api/job-history", params=params).raise_for_status().json()["rows"]

    result = rows(state="review", q="%_A")
    assert len(result) == 1 and result[0]["focus"] == d["id"]
    assert result[0]["total"] == 4 and result[0]["review"] == 2
    assert not rows(state="approved", q="星河")
    assert rows(state="approved", q=job[:8])[0]["focus"] == a["id"]
    assert rows(state="open")[0]["focus"] == c["id"]
    assert not rows(q="' OR 1=1 --")


def test_price_range_is_blocked_at_every_review_boundary(client):
    source = "品名：青谷水壶；品类：水壶；容量：480毫升；备注：🎒活动售价９９元至１２９元。"
    job = submit(client, [dict(category="杯壶", text=source)])
    row = wait(client, job)[0]
    (span,) = row["report"]["conflicts"]["价格"]
    assert row["source"][span["start"] : span["end"]] == span["quote"] == "99元至129元"
    for endpoint in ("99元", "129元"):
        fields = {**quotes(row), "价格": endpoint}
        preview = client.post(
            f"/api/items/{row['id']}/preview", json=dict(version=row["version"], fields=fields)
        )
        assert not preview.json()["approvable"]
        assert decision(client, row, fields=fields).status_code == 422
    assert client.get(f"/api/jobs/{job}/export").status_code == 409
    assert decision(client, row, "reject", note="请确认本款唯一售价").is_success


def test_hybrid_worker_uses_actual_route_and_rechecks_evidence(tmp_path):
    from app.inference import Hybrid

    calls = []

    def predict(item):
        calls.append(item.text)
        raise RuntimeError("device")

    mixed = dict(examples[0], text=examples[0]["text"] + "；备注：仅供展示")
    with TestClient(create_app(tmp_path / "hybrid.db", Hybrid(predict), "hybrid")) as c:
        job = submit(c, [examples[0], mixed])
        a, b = wait(c, job)
        assert calls == [mixed["text"]]
        assert (a["model"], a["status"]) == ("rules", "review")
        assert (b["model"], b["status"]) == ("adapter", "failed")
        for row in (a, b):
            event = c.get(f"/api/items/{row['id']}/events").json()[-1]["detail"]
            assert event["engine"] == "hybrid" and event["model"] == row["model"]
        assert c.get(f"/api/jobs/{job}/export").status_code == 409
        assert decision(c, a, fields={**quotes(a), "价格": "88元"}).status_code == 422
        assert decision(c, a, fields=quotes(a)).is_success


def test_review_summary_counts_only_approved_comparisons(client):
    job = submit(client, [examples[0], *examples])
    url = f"/api/jobs/{job}/summary"
    a, b, c, d = wait(client, job)
    assert client.get(url).json()["edit_rate"] is None
    assert decision(client, a, fields=quotes(a)).is_success
    changed = quotes(b)
    del changed["包装"]
    assert decision(client, b, fields=changed).is_success
    assert decision(client, c, "reject", note="不导出备注").is_success
    before = client.get(f"/api/jobs/{job}").json()
    res = client.get(url)
    assert res.is_success
    data = res.json()
    assert data["counts"] == dict(unchanged=1, edited=1, rejected=1, manual=0, open=1)
    assert data["comparable"] == data["approved"] == 2
    assert data["edit_rate"] == 0.5
    assert data["fields"] == {"包装": 1}
    assert data["rows"][1]["changes"] == {"added": [], "changed": [], "removed": ["包装"]}
    assert [r["id"] for r in data["rows"]] == [i["id"] for i in (a, b, c, d)]
    assert all(
        value not in res.text for value in ["不导出备注", "森屿", "牛皮纸盒", "129元", "云帆"]
    )
    assert client.get(url).json() == data
    assert client.get(f"/api/jobs/{job}").json() == before
    assert client.get("/api/jobs/not-found/summary").status_code == 404


def test_review_summary_manual_is_not_edit(tmp_path):
    with TestClient(create_app(tmp_path / "db", lambda _: "{", "adapter")) as c:
        job = submit(c, examples[:1])
        row = wait(c, job)[0]
        url = f"/api/jobs/{job}/summary"
        assert c.get(url).json()["counts"]["open"] == 1
        assert decision(c, row, fields=json.loads(rules(Item(**examples[0])))).is_success
        data = c.get(url).json()
        assert data["counts"]["manual"] == data["approved"] == 1
        assert not data["fields"] and not data["comparable"] and data["edit_rate"] is None


def test_review_summary_uses_candidate_not_generated_alias(tmp_path):
    def predict(item):
        fields = json.loads(rules(item))
        fields["售价"] = fields.pop("价格")
        fields.pop("包装")
        fields["商品卖点"] = "单手"
        return json.dumps(fields, ensure_ascii=False)

    with TestClient(create_app(tmp_path / "db", predict, "adapter")) as c:
        job = submit(c, [dict(examples[0], text=examples[0]["text"].replace("商品卖点：", "可"))])
        row = wait(c, job)[0]
        assert row["report"]["aliases"] == {"售价": "价格"}
        assert decision(c, row, fields=json.loads(rules(Item(**examples[0])))).is_success
        data = c.get(f"/api/jobs/{job}/summary").json()
        assert data["rows"][0]["changes"] == dict(added=["包装"], changed=["商品卖点"], removed=[])


def test_only_the_current_offer_survives_preview_approval_and_export(client):
    source = "名称：竹纹杯；品类：茶杯；容量：350ml；原售价：199元；运费：8元；现价：159元"
    job = submit(client, [dict(category="杯壶", text=source)])
    item = wait(client, job)[0]
    assert [row["kind"] for row in item["report"]["amounts"]] == ["excluded", "excluded", "offer"]
    for price in ["199元", "8元"]:
        fields = dict(quotes(item), 价格=price)
        body = dict(version=item["version"], fields=fields)
        preview = (
            client.post(f"/api/items/{item['id']}/preview", json=body).raise_for_status().json()
        )
        assert not preview["approvable"]
        assert decision(client, item, fields=fields).status_code == 422
    assert decision(client, item, fields=quotes(item)).is_success
    exported = client.get(f"/api/jobs/{job}/export").raise_for_status().json()
    assert exported[0]["价格"] == "159.00" and "amounts" not in exported[0]
