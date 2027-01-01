"""Single-host queue. Never hold the SQLite write lock during generation."""

import hashlib
import json
import math
import sqlite3
import time
from contextlib import contextmanager
from itertools import groupby
from pathlib import Path
from uuid import uuid4

from app.domain import (
    REQUIRED,
    Item,
    clean,
    name_boundary,
    normalize,
    parse,
    review_candidates,
    review_fields,
    schema,
)
from app.inference import Hybrid

DDL = """
CREATE TABLE IF NOT EXISTS jobs(
 id TEXT PRIMARY KEY, token TEXT UNIQUE NOT NULL, digest TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS by_created ON jobs(created DESC,id DESC);
CREATE TABLE IF NOT EXISTS items(
 id INTEGER PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(id), category TEXT NOT NULL, text TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'queued', version INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
 model TEXT, raw TEXT, report TEXT, error TEXT, ms INTEGER);
CREATE INDEX IF NOT EXISTS by_status ON items(status,id);
CREATE INDEX IF NOT EXISTS by_job ON items(job,id);
CREATE TABLE IF NOT EXISTS corrections(
 original INTEGER PRIMARY KEY REFERENCES items(id),
 replacement INTEGER NOT NULL UNIQUE REFERENCES items(id),
 CHECK(replacement>original));
CREATE TABLE IF NOT EXISTS catalog(
 item INTEGER PRIMARY KEY REFERENCES items(id), record TEXT NOT NULL, approved REAL NOT NULL);
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY,item INTEGER REFERENCES items(id), kind TEXT NOT NULL, detail TEXT NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS by_item_event ON events(item,kind,id);
"""


CHAIN = """WITH RECURSIVE chain(original, item, depth) AS (
    SELECT id,id,0 FROM items WHERE job=?
    UNION ALL
    SELECT c.original,r.replacement,c.depth+1
    FROM chain c JOIN corrections r ON r.original=c.item
)
"""


class Conflict(Exception):
    pass


class Missing(Exception):
    pass


def dump(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def require(row):
    if row is None:
        raise Missing("记录不存在")
    return row


def event(db, item, kind, detail):
    db.execute(
        "INSERT INTO events(item,kind,detail,at) VALUES (?,?,?,?)",
        (item, kind, dump(detail), time.time()),
    )


def storable_output(value):
    """Bound raw output before parsing it or copying it into two SQLite rows."""
    if not isinstance(value, str) or len(value) > 65536:
        return False
    try:
        return len(value.encode("utf-8")) <= 65536
    except UnicodeEncodeError:
        return False


def review_report(row, fields):
    """Rebuild from immutable input, never from the previous preview."""
    if row["status"] not in ("review", "failed"):
        raise Conflict("当前状态不能复核")
    item = Item(category=row["category"], text=row["text"])
    report = review_fields(item, dump(fields))
    return dict(
        report=report,
        changes=review_changes(row["report"], fields),
        approvable=not (report["issues"] or report["required_missing"]),
    )


def review_changes(saved, fields):
    previous = parse(saved or "null") or {}
    original = {k: span["quote"] for k, span in previous.get("evidence", {}).items()}
    return [
        dict(field=k, before=original.get(k), after=fields.get(k))
        for k in sorted(original.keys() | fields.keys())
        if original.get(k) != fields.get(k)
    ]


def checked_approval(row, evidence):
    """Reconstruct edits from the candidate saved before the approval."""
    try:
        detail = parse(row["detail"])
        fields = detail["fields"]
        changes = detail.get("changes")
        saved = parse(row["record"]).get("name_boundary")
        confirmed = detail.get("confirmed_name")
        if saved != confirmed or (
            saved is not None and saved != name_boundary(clean(row["text"]), evidence)
        ):
            raise Conflict("品牌与商品名称的确认记录不一致")
        if (
            row["decision"] == "approve"
            and {k: clean(v) for k, v in fields.items()}
            == {k: v["quote"] for k, v in evidence.items()}
            and (changes is None or changes == review_changes(row["report"], fields))
        ):
            return changes, confirmed
    except (ValueError, TypeError, AttributeError, KeyError):
        pass
    raise Conflict("复核记录与候选或入库证据不符，请核实")


def checked_record(raw, category, source):
    """Check offsets against the same normalized source sent with the file."""
    try:
        record = parse(raw)
        values, evidence = record["values"], record["evidence"]
        if set(REQUIRED[category]) <= values.keys() == evidence.keys() <= schema(category)[
            "properties"
        ].keys() and all(
            type(span["start"]) is int
            and type(span["end"]) is int
            and 0 <= span["start"] < span["end"] <= len(source)
            and source[span["start"] : span["end"]] == span["quote"]
            and normalize(field, span["quote"]) == values[field]
            for field, span in evidence.items()
        ):
            return values, evidence
    except (KeyError, AttributeError, ValueError, TypeError):
        pass
    raise Conflict("入库字段与原文证据不一致，请核实")


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        finally:
            db.close()

    def start(self):
        with self.connect() as db:
            db.executescript("PRAGMA journal_mode=WAL;" + DDL)
        with self.connect(True) as db:
            for row in db.execute("SELECT id FROM items WHERE status='running'"):
                event(db, row["id"], "interrupted", {})
            db.execute(
                "UPDATE items SET status='failed',error='上次进程中断，可重试',version=version+1 WHERE status='running'"
            )

    def submit(self, items, token):
        with self.connect(True) as db:
            return self._enqueue(db, items, token)

    @staticmethod
    def _enqueue(db, items, token):
        digest = hashlib.sha256(dump([i.model_dump() for i in items]).encode()).hexdigest()
        old = db.execute("SELECT id,digest FROM jobs WHERE token=?", (token,)).fetchone()
        if old:
            if old["digest"] != digest:
                raise Conflict("相同幂等键已用于其他资料")
            return old["id"]
        if (
            db.execute(
                "SELECT count(*) FROM items WHERE status IN ('queued','running')"
            ).fetchone()[0]
            + len(items)
            > 200
        ):
            raise Conflict("队列已满，请稍后重试")
        job = uuid4().hex
        db.execute("INSERT INTO jobs VALUES(?,?,?,?)", (job, token, digest, time.time()))
        db.executemany(
            "INSERT INTO items(job,category,text) VALUES(?,?,?)",
            [(job, i.category, i.text) for i in items],
        )
        return job

    def correct(self, original, version, text):
        """One immediate successor per rejection, including retries after a lost response."""
        with self.connect(True) as db:
            row = require(db.execute("SELECT * FROM items WHERE id=?", (original,)).fetchone())
            if row["status"] != "rejected" or row["version"] != version:
                raise Conflict("仅可补交当前版本的已退回商品，请刷新核对")
            updated = Item(category=row["category"], text=text)
            if clean(updated.text) == clean(row["text"]):
                raise ValueError("资料未变化，请先补充供应商确认的内容")
            prior = db.execute(
                """SELECT i.job,i.text FROM corrections r JOIN items i ON i.id=r.replacement
                   WHERE r.original=?""",
                (original,),
            ).fetchone()
            if prior:
                if prior["text"] != updated.text:
                    raise Conflict("已有另一份补交资料，请刷新后查看新批次")
                return prior["job"]
            job = self._enqueue(db, [updated], uuid4().hex)
            child = db.execute("SELECT id FROM items WHERE job=?", (job,)).fetchone()["id"]
            db.execute(
                "INSERT INTO corrections(original,replacement) VALUES(?,?)", (original, child)
            )
            event(db, original, "corrected", dict(item=child, job=job))
            event(db, child, "resubmitted", dict(item=original, job=row["job"]))
            return job

    def claim(self, model):
        with self.connect(True) as db:
            row = db.execute(
                "SELECT * FROM items WHERE status='queued' ORDER BY id LIMIT 1"
            ).fetchone()
            if not row:
                return None
            db.execute(
                """UPDATE items SET status='running',model=?,attempts=attempts+1,
                version=version+1 WHERE id=?""",
                (model, row["id"]),
            )
            return dict(row)

    def process(self, predict, model):
        configured = model
        row = self.claim(model)
        if not row:
            return False
        start = time.perf_counter()
        raw = report = error = None
        item = Item(category=row["category"], text=row["text"])
        try:
            if isinstance(predict, Hybrid):
                model, predict = predict.select(item)
            output = predict(item)
        except Exception:
            error = "模型推理失败，请检查设备和权重后重试"
        else:
            try:
                if not storable_output(output):
                    raise ValueError("模型输出须为不超过 64 KiB 的 UTF-8 文本，请核对原文或重试")
                raw = output
                report = review_candidates(item, raw)
            except ValueError as exc:
                error = str(exc)
        if error:
            # Keep independent source conflicts visible during manual recovery.
            report = review_fields(item, "{}")
        ms = round((time.perf_counter() - start) * 1000)
        state = "failed" if error else "review"
        with self.connect(True) as db:
            # claim() returns the pre-claim row and advances its version once.
            saved = db.execute(
                """UPDATE items SET status=?,raw=?,report=?,error=?,ms=?,model=?,version=version+1
                   WHERE id=? AND status='running' AND version=?""",
                (state, raw, dump(report), error, ms, model, row["id"], row["version"] + 1),
            )
            if not saved.rowcount:
                return True  # A newer attempt or a recovered decision owns this item.
            detail = dict(model=model, raw=raw, error=error, ms=ms)
            if configured == "hybrid":
                detail["engine"] = configured
            if report and report.get("aliases"):
                detail["aliases"] = report["aliases"]
            event(db, row["id"], state, detail)
        return True

    def list_jobs(self, state="all", q="", after=None, limit=12):
        """Seek by stable creation order. Count the full batch, focus the first match."""
        with self.connect() as db:
            params = {"state": state, "query": q.strip(), "take": limit + 1}
            seek = ""
            if after:
                anchor = require(
                    db.execute("SELECT created FROM jobs WHERE id=?", (after,)).fetchone()
                )
                params.update(created=anchor["created"], anchor=after)
                seek = "AND (j.created,j.id) < (:created,:anchor)"
            rows = [
                dict(r)
                for r in db.execute(
                    f"""WITH page AS (
                    SELECT j.id,j.created,
                    (SELECT m.id FROM items m WHERE m.job=j.id
                      AND (:state='all' OR m.status=:state
                        OR (:state='open' AND m.status IN ('review','failed'))
                        OR (:state='pending' AND m.status IN ('queued','running')))
                      AND (:query='' OR instr(m.text,:query)>0 OR instr(j.id,lower(:query))=1)
                      ORDER BY m.id LIMIT 1) AS focus
                    FROM jobs j WHERE focus IS NOT NULL {seek}
                    ORDER BY j.created DESC,j.id DESC LIMIT :take
                )
                SELECT p.id,p.created,p.focus,count(*) total,
                    sum(i.status IN ('queued','running')) pending,sum(i.status='failed') failed,
                    sum(i.status='review') review,sum(i.status='approved') approved,
                    sum(i.status='rejected') rejected
                FROM page p JOIN items i ON i.job=p.id GROUP BY p.id
                ORDER BY p.created DESC,p.id DESC""",
                    params,
                )
            ]
            return dict(
                rows=rows[:limit], next=rows[limit - 1]["id"] if len(rows) > limit else None
            )

    def jobs(self):
        rows = self.list_jobs(limit=100)["rows"]
        for row in rows:
            row.pop("focus")
        return rows

    def get(self, job):
        with self.connect() as db:
            result = dict(
                require(db.execute("SELECT id,created FROM jobs WHERE id=?", (job,)).fetchone())
            )
            rows = []
            for r in db.execute(
                """SELECT i.*,c.record, prev.id AS prev_id,prev.job AS prev_job,prev.text AS prev_text,
                   nxt.id AS next_id,nxt.job AS next_job,nxt.status AS next_status,
                   (SELECT detail FROM events e WHERE e.item=prev.id AND e.kind='reject'
                     ORDER BY e.id DESC LIMIT 1) AS prev_reject
                   FROM items i LEFT JOIN catalog c ON c.item=i.id
                   LEFT JOIN corrections a ON a.replacement=i.id
                   LEFT JOIN items prev ON prev.id=a.original
                   LEFT JOIN corrections b ON b.original=i.id
                   LEFT JOIN items nxt ON nxt.id=b.replacement
                   WHERE i.job=? ORDER BY i.id""",
                (job,),
            ):
                row = {k: r[k] for k in r.keys() if not k.startswith(("prev_", "next_"))}
                if r["prev_id"] is not None:
                    row["previous"] = dict(
                        id=r["prev_id"],
                        job=r["prev_job"],
                        text=r["prev_text"],
                        reason=json.loads(r["prev_reject"] or "{}").get("note", ""),
                    )
                if r["next_id"] is not None:
                    row["following"] = dict(
                        id=r["next_id"], job=r["next_job"], status=r["next_status"]
                    )
                for key in ("report", "record"):
                    row[key] = json.loads(row[key] or "null")
                row["source"] = clean(row["text"])
                rows.append(row)
            return dict(
                result,
                items=rows,
                total=len(rows),
                finished=sum(r["status"] not in ("queued", "running") for r in rows),
            )

    def reconciliation(self, job, *, export=False):
        """Follow each slot to its last submission in a single read snapshot."""
        if export:
            return self.export_products(job, resolved=True)
        with self.connect() as db:
            require(db.execute("SELECT id FROM jobs WHERE id=?", (job,)).fetchone())
            # Each edge is unique and strictly increases the item ID (DDL).
            leaves = db.execute(
                CHAIN
                + """
                   SELECT c.original,c.depth,i.id,i.job,i.category,i.status,k.item AS stored
                   FROM chain c JOIN items i ON i.id=c.item
                   LEFT JOIN catalog k ON k.item=c.item
                   WHERE NOT EXISTS (SELECT 1 FROM corrections r WHERE r.original=c.item)
                   ORDER BY c.original""",
                (job,),
            ).fetchall()
        rows = []
        approved = 0
        for position, leaf in enumerate(leaves, 1):
            row = dict(leaf)
            if row.pop("stored") is not None and row["status"] == "approved":
                approved += 1
            rows.append(dict(row, position=position))
        return dict(
            total=len(rows),
            approved=approved,
            complete=bool(rows) and approved == len(rows),
            rows=rows,
        )

    def export_products(self, job, *, resolved=False):
        """Project only checked fields. Never expose notes or candidate data."""
        rows = self._verified_items(job, resolved)
        return [
            {
                **({"原条目": row["original"]} if resolved else {}),
                "id": row["id"],
                "类目": row["category"],
                **row["values"],
            }
            for row in rows
        ]

    def evidence_bundle(self, job):
        """Keep every version in input order, without exporting raw model logs."""
        items = self._verified_items(job, True)
        version = 2 if any("confirmed_name" in item for item in items) else 1
        return dict(version=version, job=job, items=items)

    def _verified_items(self, job, resolved):
        # Batch downloads intentionally ignore replacements in other jobs.
        scope = (
            CHAIN
            if resolved
            else """WITH chain(original,item,depth) AS (
            SELECT id,id,0 FROM items WHERE job=?
        )"""
        )
        with self.connect() as db:
            require(db.execute("SELECT id FROM jobs WHERE id=?", (job,)).fetchone())
            rows = db.execute(
                scope
                + """
                SELECT c.original,c.depth,i.id,i.job,i.category,i.text,i.status,
                       k.record,k.approved,i.report,e.kind AS decision,e.detail
                FROM chain c JOIN items i ON i.id=c.item
                LEFT JOIN catalog k ON k.item=i.id
                LEFT JOIN events e ON e.id=(
                  SELECT id FROM events WHERE item=i.id AND kind IN ('reject','approve')
                  ORDER BY id DESC LIMIT 1)
                ORDER BY c.original,c.depth""",
                (job,),
            ).fetchall()
        items = []
        for original, versions in groupby(rows, key=lambda r: r["original"]):
            *previous, final = versions
            if (final["status"] == "approved") != (final["record"] is not None):
                raise Conflict("入库状态与商品记录不一致，请核实")
            if final["status"] != "approved" and not resolved:
                continue
            if final["status"] != "approved":
                raise Conflict("请先完成所有商品的复核和补交入库")
            revisions = []
            for row in previous:
                try:
                    reason = parse(row["detail"] or "{}").get("note")
                except (ValueError, AttributeError):
                    reason = None
                if (
                    row["status"] != "rejected"
                    or row["decision"] != "reject"
                    or row["record"] is not None
                    or row["category"] != final["category"]
                    or not isinstance(reason, str)
                    or not reason.strip()
                ):
                    raise Conflict("退回记录不完整，无法导出证据")
                revisions.append(
                    dict(id=row["id"], job=row["job"], source=clean(row["text"]), reason=reason)
                )
            if type(final["approved"]) not in (int, float) or not 0 < final["approved"] < math.inf:
                raise Conflict("入库时间无效，请核实")
            source = clean(final["text"])
            values, evidence = checked_record(final["record"], final["category"], source)
            changes, confirmed = checked_approval(final, evidence)
            items.append(
                dict(
                    original=original,
                    id=final["id"],
                    job=final["job"],
                    category=final["category"],
                    approved=final["approved"],
                    source=source,
                    evidence=evidence,
                    values=values,
                    revisions=revisions,
                    changes=changes,
                    **({"confirmed_name": confirmed} if confirmed else {}),
                )
            )
        if not items:
            raise Conflict("没有可导出的入库证据" if resolved else "还没有已入库商品")
        return items

    def history(self, item):
        with self.connect() as db:
            require(db.execute("SELECT id FROM items WHERE id=?", (item,)).fetchone())
            return [
                dict(r, detail=json.loads(r["detail"]))
                for r in db.execute("SELECT * FROM events WHERE item=? ORDER BY id", (item,))
            ]

    def preview(self, item, version, fields):
        with self.connect() as db:
            row = require(db.execute("SELECT * FROM items WHERE id=?", (item,)).fetchone())
            if row["version"] != version:
                raise Conflict("记录已更新，请刷新")
        return review_report(row, fields)

    def decide(self, item, version, action, fields, note, confirmed_name=None):
        with self.connect(True) as db:
            row = require(db.execute("SELECT * FROM items WHERE id=?", (item,)).fetchone())
            if row["version"] != version:
                raise Conflict("记录已更新，请刷新")
            detail = dict(fields=fields, note=note)
            if action == "retry":
                if row["status"] != "failed" or row["attempts"] >= 3:
                    raise Conflict("仅失败项可重试，最多执行三次")
                if (
                    db.execute(
                        "SELECT count(*) FROM items WHERE status IN ('queued','running')"
                    ).fetchone()[0]
                    >= 200
                ):
                    raise Conflict("队列已满")
                db.execute(
                    "UPDATE items SET status='queued',version=version+1,raw=NULL,report=NULL,ms=NULL,error=NULL WHERE id=?",
                    (item,),
                )
            else:
                if row["status"] not in ("review", "failed"):
                    raise Conflict("当前状态不能复核")
                if action == "approve":
                    result = review_report(row, fields)
                    checked = result["report"]
                    detail["changes"] = result["changes"]
                    if not result["approvable"]:
                        raise ValueError(
                            "请核对原文和必填项 · "
                            + "、".join(checked["issues"] + checked["required_missing"])
                        )
                    split = checked.get("name_boundary")
                    if split != confirmed_name:
                        raise ValueError("请校验草稿并重新确认品牌与商品名称的分界")
                    if split:
                        detail["confirmed_name"] = split
                    db.execute(
                        "INSERT INTO catalog VALUES(?,?,?)",
                        (item, dump(checked), time.time()),
                    )
                elif action != "reject" or not note.strip():
                    raise ValueError("请填写退回原因")
                db.execute(
                    "UPDATE items SET status=?,version=version+1 WHERE id=?",
                    ("approved" if action == "approve" else "rejected", item),
                )
            event(db, item, action, detail)
            return row["job"]
