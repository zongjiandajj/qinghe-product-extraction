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


def rejected(client):
    job = submit(client, [examples[1]])
    original = wait(client, job)[0]
    assert decision(client, original, "reject", note="请供应商补充实际售价").is_success
    return wait(client, job)[0]


def correction(client, row, text):
    return client.post(
        f"/api/items/{row['id']}/corrections",
        json={"version": row["version"], "text": text},
    )


def test_corrected_item_keeps_original_separate_and_requires_new_confirmation(client):
    old = rejected(client)
    new_text = old["text"] + "；现价：219元"
    response = correction(client, old, new_text)
    assert response.status_code == 202
    job = response.json()["id"]
    assert job != old["job"]
    new = wait(client, job)[0]
    assert new["status"] == "review" and new["category"] == old["category"]
    assert new["previous"]["id"] == old["id"]
    assert new["previous"]["text"] == old["text"]
    assert new["previous"]["reason"] == "请供应商补充实际售价"
    assert client.get(f"/api/jobs/{job}/export").status_code == 409
    assert decision(client, new, fields=quotes(new)).is_success
    assert client.get(f"/api/jobs/{job}/export").json()[0]["价格"] == "219.00"
    assert client.get(f"/api/jobs/{old['job']}/export").status_code == 409
    after = wait(client, old["job"])[0]
    assert after["following"] == {"id": new["id"], "job": job, "status": "approved"}
    assert all(after[k] == old[k] for k in ["version", "text", "status", "report", "raw", "record"])
    assert correction(client, old, new_text).json() == response.json()
    assert len(client.get("/api/jobs").json()) == 2
    for r, event in ((old, "corrected"), (new, "resubmitted")):
        history = client.get(f"/api/items/{r['id']}/events").json()
        assert len([e for e in history if e["kind"] == event]) == 1


def test_correction_checks_version_state_and_normalized_change(client):
    old = rejected(client)
    changed = old["text"] + "；售价99元"
    assert correction(client, dict(old, version=old["version"] - 1), changed).status_code == 409
    for text in ["", "  ", "资料" * 1300, old["text"].replace("：", ":") + "\u200b "]:
        assert correction(client, old, text).status_code == 422
    url = f"/api/items/{old['id']}/corrections"
    assert (
        client.post(
            url, json={"text": changed, "category": "杯壶", "version": old["version"]}
        ).status_code
        == 422
    )
    job = correction(client, old, changed).json()["id"]
    new = wait(client, job)[0]
    assert correction(client, new, "再修改").status_code == 409
    assert decision(client, new, "reject", note="需更正").is_success
    again = wait(client, job)[0]
    third = wait(client, correction(client, again, changed + "；颜色：雾白").json()["id"])[0]
    assert third["previous"]["id"] == again["id"]
    assert wait(client, job)[0]["previous"]["id"] == old["id"]
    assert wait(client, job)[0]["following"]["id"] == third["id"]


def test_concurrent_corrections_create_only_one_successor(client):
    old = rejected(client)
    texts = [old["text"] + f"；售价：{n}元" for n in [89, 99, 89, 99]]
    with ThreadPoolExecutor(4) as pool:
        responses = list(pool.map(lambda text: correction(client, old, text), texts))
    assert sorted(r.status_code for r in responses) == [202, 202, 409, 409]
    assert len({r.json()["id"] for r in responses if r.is_success}) == 1
    assert len(client.get("/api/jobs").json()) == 2


def test_correction_upgrade_capacity_and_atomic_lineage(tmp_path, monkeypatch):
    from app import store as storage

    db = Store(tmp_path / "older.db")
    db.start()
    item = Item(**examples[1])
    before = db.submit([item], "original")
    db.process(rules, "rules")
    row = db.get(before)["items"][0]
    db.decide(row["id"], row["version"], "reject", {}, "核对售价")
    old = db.get(before)["items"][0]
    # Simulate opening a catalog created before the link table existed.
    with db.connect(True) as conn:
        conn.execute("DROP TABLE corrections")
    db.start()
    assert db.get(before)["items"] == [old]
    text = item.text + "；售价：99元"
    original = storage.event

    def fail_child(conn, child, kind, detail):
        if kind == "resubmitted":
            raise RuntimeError("event write failed")
        original(conn, child, kind, detail)

    with monkeypatch.context() as m:
        m.setattr(storage, "event", fail_child)
        with pytest.raises(RuntimeError, match="event write"):
            db.correct(old["id"], old["version"], text)
    assert len(db.jobs()) == 1 and db.history(old["id"])[-1]["kind"] == "reject"
    assert "following" not in db.get(before)["items"][0]
    for i in range(4):
        db.submit([item] * 50, "full-" + str(i))
    with pytest.raises(Conflict, match="队列已满"):
        db.correct(old["id"], old["version"], text)
    assert len(db.jobs()) == 5
    db.process(rules, "rules")
    replacement = db.correct(old["id"], old["version"], text)
    db.start()
    assert db.correct(old["id"], old["version"], text) == replacement
    assert db.get(replacement)["items"][0]["previous"]["reason"] == "核对售价"


def test_conflicting_decision_does_not_change_a_real_review(client):
    job = submit(client, examples[:1])
    (row,) = wait(client, job)
    endpoint = f"/api/items/{row['id']}"
    before = client.get(endpoint + "/events").json()
    valid = json.dumps({"version": row["version"], "action": "approve", "fields": quotes(row)})
    ambiguous = '{"action":"reject",' + valid[1:]
    response = client.post(
        endpoint + "/decision", content=ambiguous, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422 and "重复" in response.json()["detail"]
    assert client.get(endpoint + "/events").json() == before
    assert wait(client, job) == [row]
    assert decision(client, row, fields=quotes(row)).status_code == 200


def test_cannot_approve_battery_energy_as_power(client):
    item = {"category": "数码", "text": "商品名称:星云电源;品类:电源;电池能量65Wh;售价:99元"}
    job = submit(client, [item])
    (row,) = wait(client, job)
    assert decision(client, row, fields={**quotes(row), "功率": "65W"}).status_code == 422
    assert client.get("/api/jobs/" + job + "/export").status_code == 409
    assert wait(client, job)[0]["version"] == row["version"]


def test_manual_size_requires_independent_evidence(client):
    item = {"category": "服饰", "text": "名称:山岚卫衣;品类:卫衣;版型为宽松，只有XL码;售价:90元"}
    job = submit(client, [item])
    (row,) = wait(client, job)
    for value in ("宽松", "L", "90"):
        fields = {**quotes(row), "尺码": value}
        preview = (
            client.post(
                f"/api/items/{row['id']}/preview",
                json={"fields": fields, "version": row["version"]},
            )
            .raise_for_status()
            .json()
        )
        assert not preview["approvable"]
        assert decision(client, row, fields=fields).status_code == 422
    assert decision(client, row, fields={**quotes(row), "尺码": "XL"}).is_success
    assert client.get(f"/api/jobs/{job}/export").json()[0]["尺码"] == "XL"


def test_reconcile_multiple_siblings_and_repeated_returns(client):
    import csv
    from io import StringIO

    job = submit(client, [examples[1], examples[0], examples[1]])
    url = f"/api/jobs/{job}"
    download = url + "/export?scope=resolved"
    a, b, c = wait(client, job)
    assert decision(client, b, fields=quotes(b)).is_success
    for row in (a, c):
        assert decision(client, row, "reject", note="请核价").is_success
    a, _, c = wait(client, job)
    assert client.get(download).status_code == 409

    def replace(row, price):
        text = examples[1]["text"] + f"；现价：{price}元"
        return wait(client, correction(client, row, text).json()["id"])[0]

    last = replace(c, 229)
    assert decision(client, last, fields=quotes(last)).is_success
    middle = replace(a, 200)
    assert decision(client, middle, "reject", note="请再核价").is_success
    first = replace(wait(client, middle["job"])[0], 219)
    report = client.get(url + "/reconciliation").raise_for_status().json()
    assert report["approved"] == 2 and not report["complete"]
    assert [r["depth"] for r in report["rows"]] == [2, 0, 1]
    assert [r["id"] for r in report["rows"]] == [first["id"], b["id"], last["id"]]
    assert report["rows"][0]["job"] == first["job"]
    assert all("text" not in r and "record" not in r for r in report["rows"])
    assert client.get(download + "&format=csv").status_code == 409
    assert decision(client, first, fields=quotes(first)).is_success
    assert client.get(url + "/reconciliation").json()["complete"]
    products = client.get(download).raise_for_status().json()
    assert [r["原条目"] for r in products] == [a["id"], b["id"], c["id"]]
    assert [r["价格"] for r in products] == ["219.00", "129.00", "229.00"]
    stream = client.get(download + "&format=csv").content.decode("utf-8-sig")
    assert [int(r["id"]) for r in csv.DictReader(StringIO(stream))] == [r["id"] for r in products]
    assert [r["id"] for r in client.get(url + "/export").json()] == [b["id"]]
    assert [r["status"] for r in wait(client, job)] == ["rejected", "approved", "rejected"]
    assert client.get(url + "/export?scope=typo").status_code == 422
    assert client.get("/api/jobs/unknown/reconciliation").status_code == 404
    assert client.get("/api/jobs/unknown/export?scope=resolved").status_code == 404


def test_competing_measurements_block_preview_and_approval(client):
    item = dict(
        category="数码", text="品名:青岚电源;品类:电源;功率:65W;价格:99元;另一个接口输出20W"
    )
    job = submit(client, [item])
    row = wait(client, job)[0]
    assert len(row["report"]["conflicts"]["功率"]) == 2
    fields = {**quotes(row), "功率": "65W"}
    url = f"/api/items/{row['id']}/preview"
    assert not client.post(url, json=dict(version=row["version"], fields=fields)).json()[
        "approvable"
    ]
    assert decision(client, row, fields=fields).status_code == 422
    assert client.get(f"/api/jobs/{job}/export").status_code == 409


@pytest.mark.parametrize("output", ["{", '{"容量":"1L","用户私有字段":"123"}', None])
def test_empty_model_result_keeps_independent_source_checks(tmp_path, output):
    def infer(item):
        if output is None:
            raise RuntimeError("private debug")
        return output

    item = dict(category="数码", text="品名:双口电源;品类:电源;输入20W;输出65W;价格:99元")
    with TestClient(create_app(tmp_path / "failed.db", infer, "adapter")) as c:
        row = wait(c, submit(c, [item]))[0]
        assert row["status"] == "failed" and not row["report"]["values"]
        assert len(row["report"]["conflicts"]["功率"]) == 2
        assert "用户私有字段" not in row["error"] and "private" not in row["error"]
        if output and "容量" in output:
            assert "容量不属于数码类目" in row["error"] and "1 个未定义字段" in row["error"]
        fields = {"商品名称": "双口电源", "品类": "电源", "功率": "65W", "价格": "99元"}
        assert not preview(c, row, fields).json()["approvable"]
        assert decision(c, row, fields=fields).status_code == 422


def test_evidence_download_groups_the_entire_revision_chain(client):
    job = submit(client, [examples[1], examples[0]], token="private-token")
    url = f"/api/jobs/{job}/evidence"
    assert client.get("/api/jobs/missing/evidence").status_code == 404
    assert client.get(url).status_code == 409
    a, b = wait(client, job)
    kept = quotes(b)
    kept.pop("包装")
    assert decision(client, b, fields=kept).is_success
    for reason, price in [("缺少现价", "199"), ("再次确认", "２１９")]:
        assert decision(client, a, "reject", note=reason).is_success
        assert client.get(url).status_code == 409
        a = wait(client, a["job"])[0]
        updated = "🏷；" + examples[1]["text"] + f"；现价：{price}元"
        a = wait(client, correction(client, a, updated).json()["id"])[0]
    assert client.get(url).status_code == 409
    assert decision(client, a, fields=quotes(a)).is_success
    before = wait(client, job)
    result = client.get(url).raise_for_status()
    assert "attachment" in result.headers["Content-Disposition"]
    assert "no-store" in result.headers["cache-control"]
    assert "private-token" not in result.text
    data = result.json()
    assert data["job"] == job and data["version"] == 1
    first, second = data["items"]
    assert [first["original"], second["original"]] == [r["id"] for r in before]
    assert [i["reason"] for i in first["revisions"]] == ["缺少现价", "再次确认"]
    assert first["id"] == a["id"] and first["values"]["价格"] == "219.00"
    assert first["source"].endswith("219元") and first["source"].startswith("🏷")
    assert second["revisions"] == []
    assert second["changes"] == [{"field": "包装", "before": "牛皮纸盒", "after": None}]
    for row in data["items"]:
        assert set(row["evidence"]) == set(row["values"])
        for span in row["evidence"].values():
            assert row["source"][span["start"] : span["end"]] == span["quote"]
        assert not {"raw", "detail", "token", "report"} & set(row)
    assert client.get(url).json() == data
    from scripts.check_evidence import verify

    products = client.get(f"/api/jobs/{job}/export?scope=resolved").json()
    assert "2 件商品，2 次补交" in verify(products, data)
    from scripts.check_evidence import verify_csv

    stream = client.get(f"/api/jobs/{job}/export?format=csv&scope=resolved").text
    assert verify_csv(stream, data) == verify(products, data)
    with pytest.raises(ValueError, match="第 1 件的 价格"):
        verify_csv(stream.replace("219.00", "219"), data)
    with pytest.raises(ValueError, match="整批导出"):
        verify([{k: v for k, v in row.items() if k != "原条目"} for row in products], data)
    assert wait(client, job) == before
    assert client.get(f"/api/jobs/{a['job']}/evidence").json()["items"][0]["revisions"] == []


@pytest.mark.parametrize("mismatch", ["offset", "price", "missing", "incomplete"])
def test_evidence_download_refuses_misaligned_catalog_record(tmp_path, mismatch):
    store = Store(tmp_path / "broken.db")
    store.start()
    job = store.submit([Item(**examples[0])], "broken")
    store.process(rules, "rules")
    (row,) = store.get(job)["items"]
    store.decide(row["id"], row["version"], "approve", quotes(row), "")
    with store.connect(True) as db:
        record = json.loads(db.execute("SELECT record FROM catalog").fetchone()[0])
        if mismatch == "offset":
            record["evidence"]["价格"]["start"] += 1
        elif mismatch == "price":
            record["values"]["价格"] = "119.00"
        elif mismatch == "missing":
            record["evidence"].pop("价格")
            record["values"].pop("价格")
        else:
            record["evidence"]["价格"].pop("start")
        db.execute("UPDATE catalog SET record=?", (json.dumps(record),))
    with pytest.raises(Conflict, match="证据"):
        store.evidence_bundle(job)


@pytest.mark.parametrize(
    "change", ["value", "source", "order", "offset", "count", "both", "lineage", "version"]
)
def test_offline_evidence_check_detects_mismatch(client, change):
    from scripts.check_evidence import verify

    job = submit(client, [examples[0], examples[0]])
    for row in wait(client, job):
        assert decision(client, row, fields=quotes(row)).is_success
    products = client.get(f"/api/jobs/{job}/export?scope=resolved").json()
    bundle = client.get(f"/api/jobs/{job}/evidence").json()
    assert "2 件商品" in verify(products, bundle)
    first = bundle["items"][0]
    if change == "value":
        products[0]["价格"] = "140.00"
    elif change == "source":
        first["source"] = first["source"].replace("129元", "139元")
    elif change == "order":
        bundle["items"].reverse()
        products.reverse()
    elif change == "offset":
        first["evidence"]["价格"]["start"] += 1
    elif change == "count":
        products.pop()
    elif change == "both":
        first["values"]["价格"] = products[0]["价格"] = "119.00"
    elif change == "lineage":
        first["job"] = "a" * 32
    else:
        bundle["version"] = True
    with pytest.raises(ValueError):
        verify(products, bundle)


def test_check_direct_download_without_the_database(client, tmp_path):
    import subprocess
    import sys

    job = submit(client, [examples[0]])
    (row,) = wait(client, job)
    assert decision(client, row, fields=quotes(row)).is_success
    paths = []
    for name in ("export", "evidence"):
        path = tmp_path / (name + ".json")
        path.write_bytes(client.get(f"/api/jobs/{job}/{name}").raise_for_status().content)
        paths.append(path)
    args = [sys.executable, "-m", "scripts.check_evidence", *paths]
    check = subprocess.run(args, capture_output=True, text=True)
    assert check.returncode == 0 and "1 件商品" in check.stdout
    paths[0].write_text('[{"价格":"1元","价格":"2元"}]')
    check = subprocess.run(args, capture_output=True, text=True)
    assert check.returncode == 1 and "核对失败" in check.stderr


def test_uncertain_note_blocks_preview_approval_and_export(client):
    text = "品名：松雨水杯；品类：水杯；容量：480ml；售价：129元；备注：🎒现价１１９元已作废吗？"
    job = submit(client, [dict(category="杯壶", text=text)])
    row = wait(client, job)[0]
    fields = {**quotes(row), "价格": "129元"}
    preview = (
        client.post(
            f"/api/items/{row['id']}/preview", json=dict(version=row["version"], fields=fields)
        )
        .raise_for_status()
        .json()
    )
    assert not preview["approvable"]
    for span in row["report"]["conflicts"]["价格"]:
        assert row["source"][span["start"] : span["end"]] == span["quote"]
    assert decision(client, row, fields=fields).status_code == 422
    assert client.get(f"/api/jobs/{job}/export").status_code == 409
    assert decision(client, row, "reject", note="核实原价是否仍有效").is_success


@pytest.mark.parametrize("fault", ["before", "after", "duplicate", "time", "none", "key", "old"])
def test_evidence_review_metadata_is_checked(client, fault):
    from scripts.check_evidence import verify

    job = submit(client, [examples[0]])
    (row,) = wait(client, job)
    fields = quotes(row)
    fields.pop("包装")
    fields["价格"] = " １２９元 "
    assert decision(client, row, fields=fields).is_success
    products = client.get(f"/api/jobs/{job}/export").json()
    bundle = client.get(f"/api/jobs/{job}/evidence").raise_for_status().json()
    assert "1 件商品" in verify(products, bundle)
    item = bundle["items"][0]
    changes = item["changes"]
    if fault == "old":
        item["changes"] = None
        assert "1 件商品" in verify(products, bundle)
        return
    if fault == "time":
        item["approved"] = True
    elif fault == "none":
        del item["changes"]
    elif fault == "before":
        changes[0]["before"] = "不存在的金额"
    elif fault == "after":
        changes[0]["after"] = "999元"
    elif fault == "key":
        changes[1]["field"] = "未定义"
    else:
        changes.append(changes[0])
    with pytest.raises(ValueError):
        verify(products, bundle)


@pytest.mark.parametrize("fault", ["job", "source", "reason", "normalize"])
def test_offline_check_rejects_impossible_resubmission(client, fault):
    from scripts.check_evidence import verify

    job = submit(client, [examples[0]])
    (row,) = wait(client, job)
    assert decision(client, row, "reject", note="请确认售价").is_success
    (rejected,) = wait(client, job)
    text = examples[0]["text"].replace("129元", "199元")
    (child,) = wait(client, correction(client, rejected, text).json()["id"])
    assert decision(client, child, fields=quotes(child)).is_success
    products = client.get(f"/api/jobs/{job}/export?scope=resolved").json()
    bundle = client.get(f"/api/jobs/{job}/evidence").raise_for_status().json()
    assert "1 次补交" in verify(products, bundle)
    item = bundle["items"][0]
    old = item["revisions"][0]
    if fault == "job":
        item["job"] = job
    elif fault == "source":
        old["source"] = item["source"]
    elif fault == "reason":
        old["reason"] = "  "
    else:
        old["source"] += "  "
    with pytest.raises(ValueError):
        verify(products, bundle)


@pytest.mark.parametrize("fault", ["edited", "fields", "event", "candidate", "missing"])
def test_server_cross_checks_approval_against_saved_candidate_and_catalog(tmp_path, fault):
    store = Store(tmp_path / "checked.db")
    store.start()
    job = store.submit([Item(**examples[0])], "consistent")
    store.process(rules, "rules")
    (row,) = store.get(job)["items"]
    fields = quotes(row)
    fields.pop("包装")
    store.decide(row["id"], row["version"], "approve", fields, "")
    assert store.evidence_bundle(job)["items"][0]["changes"]
    with store.connect(True) as db:
        detail = json.loads(
            db.execute("SELECT detail FROM events WHERE kind='approve'").fetchone()[0]
        )
        if fault == "edited":
            detail["changes"] = []
        elif fault == "fields":
            detail["fields"]["价格"] = "100元"
        elif fault == "event":
            db.execute("UPDATE events SET kind='reject' WHERE kind='approve'")
        elif fault == "candidate":
            db.execute("UPDATE items SET report=NULL")
        else:
            db.execute("DELETE FROM events WHERE kind='approve'")
        db.execute("UPDATE events SET detail=? WHERE kind='approve'", (json.dumps(detail),))
    with pytest.raises(Conflict, match="复核"):
        store.evidence_bundle(job)


@pytest.mark.parametrize(
    "offer", ["🎁满2件现价：85元", "🎁现价：85元。此价仅限会员", "现价：85元；拼团成功才享此价"]
)
def test_only_a_conditional_price_blocks_manual_override_and_export(client, offer):
    base = "商品名称：竹影壶；品类：水壶；容量：560ml"
    source = base + "；" + offer
    job = submit(client, [dict(category="杯壶", text=source)])
    (row,) = wait(client, job)
    fields = {**quotes(row), "价格": "85元"}
    result = preview(client, row, fields).raise_for_status().json()
    assert not result["approvable"] and "普通单件售价" in str(result)
    assert decision(client, row, fields=fields).status_code == 422
    assert client.get(f"/api/jobs/{job}/export").status_code == 409
    assert decision(client, row, "reject", note="请补充普通售价").is_success
    (rejected,) = wait(client, job)
    child = correction(client, rejected, source + "；售价：105元").json()["id"]
    (replacement,) = wait(client, child)
    assert quotes(replacement)["价格"] == "105元"
    assert decision(client, replacement, fields=quotes(replacement)).is_success
    exported = client.get(f"/api/jobs/{job}/export?scope=resolved").raise_for_status().json()
    assert exported[0]["价格"] == "105.00"


def test_hybrid_keeps_both_prices_for_review_but_exports_only_the_public_one(tmp_path):
    from app.inference import Hybrid

    payload = dict(
        category="杯壶", text="品名：夏雨壶；品类：冷水壶；容量：900ml；满3件现价：71元；售价：96元"
    )
    with TestClient(create_app(tmp_path / "terms.db", Hybrid(lambda _: "{}"), "hybrid")) as c:
        job = submit(c, [payload])
        (row,) = wait(c, job)
        assert row["model"] == "rules" and row["status"] == "review"
        assert [a["quote"] for a in row["report"]["amounts"]] == ["71元", "96元"]
        export = f"/api/jobs/{job}/export"
        assert c.get(export).status_code == 409
        fields = quotes(row)
        assert decision(c, row, fields={**fields, "价格": "71元"}).status_code == 422
        assert decision(c, row, fields=fields).is_success
        data = c.get(export).raise_for_status().text
        assert "96.00" in data and "71.00" not in data


def test_shipping_benefit_is_not_packaging_even_after_manual_edit(tmp_path):
    from app.inference import Hybrid

    item = dict(
        category="数码",
        text="商品名称：浅湾投影仪；品类：投影仪；功率：45W；包装：纸箱；售价：860元。购买2件以上包邮",
    )
    with TestClient(create_app(tmp_path / "delivery.db", Hybrid(lambda _: "{}"), "hybrid")) as c:
        job = submit(c, [item])
        (row,) = wait(c, job)
        assert row["model"] == "rules"
        fields = quotes(row)
        assert fields["功率"] == "45W" and fields["包装"] == "纸箱"
        wrong = {**fields, "包装": "包邮"}
        assert not preview(c, row, wrong).json()["approvable"]
        assert decision(c, row, fields=wrong).status_code == 422
        assert decision(c, row, fields=fields).is_success
        data = c.get(f"/api/jobs/{job}/export").json()
        assert data[0]["包装"] == "纸箱" and data[0]["价格"] == "860.00"


def test_packaging_measure_is_not_exportable_even_when_found_in_text(client):
    item = dict(
        category="数码",
        text="商品名称：澜尾小音箱；品类：音箱；功率：12W；售价：156元；采用吸塑盒包装",
    )
    job = submit(client, [item])
    (row,) = wait(client, job)
    fields = quotes(row)
    wrong = {**fields, "包装": "12W"}
    assert not preview(client, row, wrong).json()["approvable"]
    assert decision(client, row, fields=wrong).status_code == 422
    assert decision(client, row, fields={**fields, "包装": "吸塑盒"}).is_success
    assert client.get(f"/api/jobs/{job}/export").json()[0]["包装"] == "吸塑盒"


@pytest.mark.parametrize("name", ["小音箱", "澜尾小音箱"])
def test_brand_needs_explicit_boundary_check_and_record(client, name):
    item = dict(category="数码", text="澜尾小音箱，品类是音箱，功率12W，售价156元")
    job = submit(client, [item])
    (row,) = wait(client, job)
    fields = dict(商品名称=name, 品牌="澜尾", 品类="音箱", 功率="12W", 价格="156元")
    boundary = preview(client, row, fields).json()["report"]["name_boundary"]
    assert boundary == dict(品牌="澜尾", 商品名称=name, 原文="澜尾小音箱")
    assert decision(client, row, fields=fields).status_code == 422
    for wrong in [True, {}, {**boundary, "品牌": "无"}, {**boundary, "商品名称": "音箱"}]:
        assert decision(client, row, fields=fields, confirmed_name=wrong).status_code == 422
    assert client.get(f"/api/jobs/{job}/export").status_code == 409
    assert decision(client, row, fields=fields, confirmed_name=boundary).is_success
    events = client.get(f"/api/items/{row['id']}/events").json()
    assert events[-1]["detail"]["confirmed_name"] == boundary
    assert client.get(f"/api/jobs/{job}/export").json()[0]["品牌"] == "澜尾"
    assert client.get(f"/api/jobs/{job}/evidence").is_success


def test_brand_merge_discards_previous_confirmation(client):
    item = dict(category="数码", text="澜尾小音箱，品类是音箱，功率12W，售价156元")
    job = submit(client, [item])
    (row,) = wait(client, job)
    fields = dict(商品名称="小音箱", 品牌="澜尾", 品类="音箱", 功率="12W", 价格="156元")
    old = preview(client, row, fields).json()["report"]["name_boundary"]
    fields.pop("品牌")
    fields["商品名称"] = "澜尾小音箱"
    assert "name_boundary" not in preview(client, row, fields).json()["report"]
    assert decision(client, row, fields=fields, confirmed_name=old).status_code == 422
    assert decision(client, row, fields=fields).is_success
    assert "品牌" not in client.get(f"/api/jobs/{job}/export").json()[0]


def test_independent_brand_evidence_needs_no_extra_confirmation(client):
    item = dict(
        category="数码", text="品牌：澜尾；商品名称：澜尾小音箱；品类：音箱；功率：12W；售价：156元"
    )
    (row,) = wait(client, submit(client, [item]))
    assert "name_boundary" not in row["report"]
    assert decision(client, row, fields=quotes(row)).is_success


@pytest.mark.parametrize("fault", ["removed", "renamed", "version", "unconfirmed", "extra"])
def test_name_confirmation_is_checked_against_original_evidence(client, fault):
    from scripts.check_evidence import verify

    item = dict(category="数码", text="澜尾小音箱；品类：音箱；功率：12W；售价：156元")
    job = submit(client, [item, examples[0]])
    a, b = wait(client, job)
    fields = {**quotes(a), "品牌": "澜尾", "商品名称": "小音箱"}
    proof = preview(client, a, fields).json()["report"]["name_boundary"]
    assert decision(client, a, fields=fields, confirmed_name=proof).is_success
    assert decision(client, b, fields=quotes(b)).is_success
    bundle = client.get(f"/api/jobs/{job}/evidence").raise_for_status().json()
    products = client.get(f"/api/jobs/{job}/export").raise_for_status().json()
    assert bundle["version"] == 2 and bundle["items"][0]["confirmed_name"] == proof
    assert "2 件商品" in verify(products, bundle)
    if fault == "removed":
        del bundle["items"][0]["confirmed_name"]
    elif fault == "renamed":
        bundle["items"][0]["confirmed_name"]["品牌"] = "别的"
    elif fault == "extra":
        bundle["items"][1]["confirmed_name"] = proof
    elif fault == "unconfirmed":
        bundle["version"] = 1
        del bundle["items"][0]["confirmed_name"]
    else:
        bundle["version"] = 1
    with pytest.raises(ValueError, match="品牌"):
        verify(products, bundle)


@pytest.mark.parametrize("table", ["catalog", "events"])
def test_export_rechecks_name_confirmation_at_both_sources(tmp_path, table):
    store = Store(tmp_path / "boundary.db")
    store.start()
    item = Item(category="数码", text="澜尾小音箱；品类：音箱；功率：12W；售价：156元")
    job = store.submit([item], "boundary")
    store.process(rules, "rules")
    (row,) = store.get(job)["items"]
    fields = {**quotes(row), "品牌": "澜尾", "商品名称": "小音箱"}
    proof = store.preview(row["id"], row["version"], fields)["report"]["name_boundary"]
    store.decide(row["id"], row["version"], "approve", fields, "", confirmed_name=proof)
    assert store.evidence_bundle(job)["version"] == 2
    with store.connect(True) as db:
        if table == "catalog":
            db.execute("UPDATE catalog SET record=json_remove(record,'$.name_boundary')")
        else:
            db.execute(
                "UPDATE events SET detail=json_remove(detail,'$.confirmed_name') WHERE kind='approve'"
            )
    with pytest.raises(Conflict, match="品牌"):
        store.evidence_bundle(job)


def test_unit_price_and_minimum_order_survive_every_review_step(client):
    base = "名称：竹纹杯；品类：茶杯；容量：350ml；"
    rows = [
        dict(category="杯壶", text=base + part)
        for part in ("售价：89元／件", "售价89元/件，2件起订")
    ]
    job = submit(client, rows)
    good, limited = wait(client, job)
    assert quotes(good)["价格"] == "89元"
    assert preview(client, good, quotes(good)).json()["approvable"]
    fields = dict(quotes(limited), 价格="89元")
    assert not preview(client, limited, fields).json()["approvable"]
    assert limited["report"]["amounts"][0]["condition"]["quote"] == "2件起订"
    assert decision(client, limited, fields=fields).status_code == 422
    assert decision(client, good, fields=quotes(good)).is_success
    assert [r["价格"] for r in client.get(f"/api/jobs/{job}/export").json()] == ["89.00"]


def test_ambiguous_sizes_cannot_bypass_review_through_a_retyped_candidate(client):
    base = "品名:雨巷短衫；品类:短衫；售价:85元；尺码:"
    job = submit(
        client,
        [dict(category="服饰", text=base + tail) for tail in ("M；另有尺码:L", "XL已售罄", "L")],
    )
    mixed, sold, single = wait(client, job)
    for row, value in ((mixed, "M"), (mixed, "L"), (sold, "XL"), (sold, "XL已售罄")):
        assert row["report"]["conflicts"]["尺码"]
        fields = dict(quotes(row), 尺码=value)
        assert not preview(client, row, fields).json()["approvable"]
        assert decision(client, row, fields=fields).status_code == 422
    assert decision(client, single, fields=quotes(single)).is_success
    assert [x["尺码"] for x in client.get(f"/api/jobs/{job}/export").json()] == ["L"]


@pytest.fixture
def csv_pair(client):
    inputs = [
        dict(category="服饰", text="名称：=1+2；品类：衬衫；尺码：S；售价：9元"),
        dict(category="服饰", text='名称：春山,"新款"；品类：短衫；尺码：M；售价：99元'),
    ]
    job = submit(client, inputs)
    for row in wait(client, job):
        assert decision(client, row, fields=quotes(row)).is_success
    csv_data = client.get(f"/api/jobs/{job}/export?format=csv").raise_for_status().content
    evidence = client.get(f"/api/jobs/{job}/evidence").raise_for_status().json()
    return csv_data.decode("utf-8"), evidence


def test_csv_check_cli_does_not_need_database_or_evaluate_cells(csv_pair, tmp_path):
    import subprocess
    import sys

    from scripts.check_evidence import verify_csv

    text, bundle = csv_pair
    assert text.startswith("\ufeff") and "'=1+2" in text and '""新款""' in text
    assert "2 件商品" in verify_csv(text.replace("\r\n", "\n"), bundle)
    products = tmp_path / "batch.CSV"
    proof = tmp_path / "proof.json"
    products.write_text(text)
    proof.write_text(json.dumps(bundle))
    cmd = [sys.executable, "-m", "scripts.check_evidence", str(products), str(proof)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0 and "2 件商品" in result.stdout
    products.write_text(text.replace("'=1+2", "=1+2"))
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 1 and "第 1 件的 商品名称" in result.stderr
    assert "=1+2" not in result.stderr


@pytest.mark.parametrize(
    "damage",
    [
        "column",
        "duplicate",
        "reorder",
        "extra",
        "missing",
        "blank",
        "cell",
        "id",
        "unsafe",
        "precision",
        "quote",
        "offset",
        "broken",
        "meta",
    ],
)
def test_csv_check_rejects_modified_download_or_evidence(csv_pair, damage):
    from scripts.check_evidence import verify_csv

    text, bundle = csv_pair
    head, first, second = text.splitlines()
    changed = {
        "column": head.replace("类目", "品类") + "\n" + first + "\n" + second,
        "duplicate": text.replace("类目", "id"),
        "reorder": "\n".join([head, second, first]),
        "extra": text + first,
        "missing": head + "\n" + first,
        "blank": text + "\n",
        "cell": head + "\n" + first + ",\n" + second,
        "id": head + "\n0" + first + "\n" + second,
        "unsafe": text.replace("'=1+2", "=1+2"),
        "precision": text.replace("9.00", "9"),
        "quote": text.replace('""新款""', '"新款"'),
        "broken": head + '\n"unfinished',
    }
    if damage == "offset":
        bundle["items"][0]["evidence"]["尺码"]["start"] += 1
    if damage == "meta":
        bundle["items"][1]["approved"] = False
    with pytest.raises(ValueError):
        verify_csv(changed.get(damage, text), bundle)


@pytest.mark.parametrize(
    "fault",
    [
        "price",
        "empty",
        "offset",
        "duplicate",
        "orphan",
        "no_catalog",
        "approved_time",
        "event",
        "hidden_field",
        "wrong_form",
    ],
)
def test_every_download_requires_the_approved_record(client, tmp_path, fault):
    job = submit(client, [examples[0], examples[0]])
    first, last = wait(client, job)
    for row in (first, last):
        assert decision(client, row, fields=quotes(row)).is_success
    store = Store(tmp_path / "test.db")
    with store.connect(True) as db:
        item = last["id"]
        current = db.execute("SELECT record FROM catalog WHERE item=?", (item,)).fetchone()[0]
        record = json.loads(current)
        if fault == "price":
            record["values"]["价格"] = "99999.00"
        elif fault == "offset":
            record["evidence"]["价格"]["start"] += 1
        elif fault == "hidden_field":
            record["values"]["id"] = "private"
        elif fault == "orphan":
            db.execute("UPDATE items SET status='review' WHERE id=?", (item,))
        elif fault == "no_catalog":
            db.execute("DELETE FROM catalog WHERE item=?", (item,))
        elif fault == "approved_time":
            db.execute("UPDATE catalog SET approved=-5 WHERE item=?", (item,))
        elif fault == "event":
            db.execute("DELETE FROM events WHERE kind='approve' AND item=?", (item,))
        elif fault == "wrong_form":
            db.execute("UPDATE events SET detail='{}' WHERE kind='approve' AND item=?", (item,))
        raw = json.dumps(record)
        if fault == "duplicate":
            raw = '{"values":{},' + raw[1:]
        if fault == "empty":
            raw = "[]"
        db.execute("UPDATE catalog SET record=? WHERE item=?", (raw, item))
    for path in (
        "evidence",
        "export",
        "export?format=csv",
        "export?scope=resolved",
        "export?scope=resolved&format=csv",
    ):
        res = client.get(f"/api/jobs/{job}/" + path)
        assert res.status_code == 409
        assert "content-disposition" not in res.headers
        assert "山岚" not in res.text and "99999" not in res.text


def test_direct_export_ignores_successor_but_resolved_checks_rejected_history(client, tmp_path):
    job = submit(client, [examples[0], examples[1]])
    first, old = wait(client, job)
    assert decision(client, first, fields=quotes(first)).is_success
    assert decision(client, old, "reject", note="补充售价").is_success
    old = wait(client, job)[1]
    new = wait(client, correction(client, old, examples[1]["text"] + "；售价：108元").json()["id"])[
        0
    ]
    assert decision(client, new, fields=quotes(new)).is_success
    url = f"/api/jobs/{job}/export"
    assert [r["id"] for r in client.get(url + "?scope=resolved").json()] == [first["id"], new["id"]]
    with Store(tmp_path / "test.db").connect(True) as db:
        db.execute("UPDATE events SET detail='[]' WHERE kind='reject'")
    assert [r["id"] for r in client.get(url).json()] == [first["id"]]
    assert client.get(url + "?scope=resolved").status_code == 409
    assert client.get(f"/api/jobs/{job}/evidence").status_code == 409


def test_pending_review_groups_open_items_without_supplier_details(client):
    job = submit(client, examples)
    a, b, c = wait(client, job)
    url = f"/api/jobs/{job}/summary"
    summary = client.get(url).json()
    assert sum(summary["pending"].values()) == 3
    assert [row["next_review"] for row in summary["rows"]] == ["confirm", "missing", "conflict"]
    assert [row["attention"] for row in summary["rows"]] == [[], ["价格"], ["价格"]]
    assert decision(client, a, fields=quotes(a)).is_success
    assert decision(client, b, "reject", note="合作方内部留言").is_success
    result = client.get(url)
    summary = result.json()
    assert sum(summary["pending"].values()) == summary["counts"]["open"] == 1
    assert summary["pending"]["conflict"] == 1
    for row in summary["rows"][:2]:
        assert "attention" not in row and "next_review" not in row
    assert all(k not in result.text for k in ["合作方", "森屿", "99元", "119元", "暮野"])


@pytest.mark.parametrize(
    "status,attempts,step",
    [
        ("queued", 0, "waiting"),
        ("running", 1, "waiting"),
        ("failed", 2, "retry"),
        ("failed", 3, "manual"),
    ],
)
def test_failure_and_processing_do_not_masquerade_as_review(status, attempts, step):
    from app.review_summary import next_review

    assert next_review(dict(status=status, attempts=attempts)) == (step, [])


def test_review_priority_does_not_expose_arbitrary_problem_text():
    from app.review_summary import next_review

    report = dict(issues=["内部供应商信息"], conflicts={"私有字段": [1]})
    row = dict(status="review", category="服饰", report=report, error=None)
    step, fields = next_review(row)
    assert step == "inspect" and "私有字段" not in fields
    report.update(conflicts={"尺码": [1]}, name_boundary={"品牌": "不应显示"})
    assert next_review(row) == ("conflict", ["尺码"])
    report.update(conflicts={}, issues=[], evidence={key: {} for key in fields})
    assert next_review(row) == ("boundary", ["品牌", "商品名称"])


def test_no_stock_or_placeholder_cannot_be_approved(client):
    base = "品名:海风背心；品类:背心；价格:85元；尺码:"
    rows = [
        dict(category="服饰", text=base + v) for v in ("M；库存：０件", "待补充", "M；库存：10件")
    ]
    job = submit(client, rows)
    sold, unknown, single = wait(client, job)
    for row, value in [(sold, "M"), (unknown, "待补充")]:
        fields = dict(quotes(row), 尺码=value)
        assert not preview(client, row, fields).json()["approvable"]
        assert decision(client, row, fields=fields).status_code == 422
    assert decision(client, single, fields=quotes(single)).is_success
    assert [x["尺码"] for x in client.get(f"/api/jobs/{job}/export").json()] == ["M"]
