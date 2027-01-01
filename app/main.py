import csv
import fcntl
import json
import logging
import os
from contextlib import asynccontextmanager
from io import StringIO
from pathlib import Path
from threading import Event, Thread
from typing import Literal
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from app.diagnostics import replay
from app.distractions import report as distraction_report
from app.domain import COMMON, EXTRA, REQUIRED, Item, schema
from app.forms import report as forms_report
from app.imports import LIMIT, ImportSource, inspect_source, require_unique_keys
from app.inference import REPO, engine
from app.packing import report as packing_report
from app.price_terms import report as terms_report
from app.prices import report as price_report
from app.quote_order import report as quote_order_report
from app.review_summary import review_summary
from app.spec_pairs import report as spec_report
from app.store import Conflict, Missing, Store
from app.target_order import report as target_order_report
from app.unit_prices import report as unit_report
from app.wording import report as wording_report

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[Item] = Field(min_length=1, max_length=LIMIT)


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    fields: dict[str, str] = Field(default_factory=dict, max_length=20)


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0, strict=True)
    text: str = Field(min_length=1, max_length=2400)


class Decision(Preview):
    confirmed_name: dict[str, str] | None = Field(default=None, max_length=3)
    action: Literal["approve", "reject", "retry"]
    note: str = Field(default="", max_length=300)


def safe_cell(value):
    if value.lstrip().startswith(("=", "-", "+", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def create_app(path=None, predict=None, kind=None):
    store = Store(path or os.getenv("DB_PATH", ".local/catalog.sqlite"))
    mode = kind or os.getenv("ENGINE", "rules")
    stop = Event()
    wake = Event()

    @asynccontextmanager
    async def lifespan(app):
        with store.path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            store.start()
            infer = predict or engine(
                mode,
                os.getenv("BASE_MODEL", REPO),
                os.getenv("DEVICE", "cpu"),
                os.getenv("ADAPTER", ""),
            )
            stop.clear()

            def loop():
                while not stop.is_set():
                    try:
                        if store.process(infer, mode):
                            continue
                    except Exception:
                        logging.exception("后台任务执行异常")
                    wake.wait(1)
                    wake.clear()

            thread = Thread(target=loop, daemon=True)
            thread.start()
            app.state.worker = thread
            try:
                yield
            finally:
                stop.set()
                wake.set()
                thread.join()

    api = FastAPI(
        title="青禾 · 商品上架信息抽取",
        version="1.0",
        lifespan=lifespan,
        dependencies=[Depends(require_unique_keys)],
    )
    api.mount("/static", StaticFiles(directory=ROOT / "app/static"), name="static")

    @api.exception_handler(Missing)
    @api.exception_handler(Conflict)
    @api.exception_handler(ValueError)
    async def invalid(request: Request, exc):
        status = 404 if isinstance(exc, Missing) else 409 if isinstance(exc, Conflict) else 422
        return JSONResponse({"detail": str(exc)}, status_code=status)

    @api.get("/", include_in_schema=False)
    def home():
        return FileResponse(ROOT / "app/static/index.html")

    @api.get("/health")
    def health():
        if not api.state.worker.is_alive():
            raise HTTPException(503, "worker unavailable")
        return {"status": "ok", "engine": mode}

    @api.get("/api/benchmarks")
    def benchmarks(split: Literal["test", "challenge"] = "test"):
        prefix = "challenge-" if split == "challenge" else ""
        return {
            k: json.loads((ROOT / "docs/results" / f"{prefix}{k}.json").read_text())
            for k in ("rules", "base", "adapter")
        }

    @api.get("/api/packing")
    def packing():
        return packing_report(ROOT / "docs/results/packing")

    @api.get("/api/unit-prices")
    def unit_prices():
        return unit_report(ROOT / "docs/results/unit-prices")

    @api.get("/api/price-terms")
    def price_terms():
        return terms_report(ROOT / "docs/results/price-terms")

    @api.get("/api/quote-order")
    def quote_order():
        return quote_order_report(ROOT / "docs/results/quote-order")

    @api.get("/api/spec-pairs")
    def spec_pairs():
        return spec_report(ROOT / "docs/results/spec-pairs")

    @api.get("/api/target-order")
    def target_order():
        return target_order_report(ROOT / "docs/results")

    @api.get("/api/distractions")
    def distractions():
        return distraction_report(ROOT / "docs/results/distractions")

    @api.get("/api/wording")
    def wording(checkpoint: Literal["best", "96", "192"] = "best"):
        return wording_report(ROOT / "docs/results", checkpoint)

    @api.get("/api/forms")
    def forms():
        return forms_report(ROOT / "docs/results")

    @api.get("/api/price-pairs")
    def price_pairs():
        return price_report(ROOT / "docs/results")

    @api.get("/api/diagnostics")
    def diagnostics(
        split: Literal["test", "challenge"] = "test",
        model: Literal["rules", "base", "adapter"] = "adapter",
        stage: Literal["raw", "validated"] = "raw",
    ):
        prefix = "challenge-" if split == "challenge" else ""
        archive = ROOT / "docs/results" / f"{prefix}{model}.json"
        rows = json.loads(archive.read_text())["rows"]
        return dict(split=split, model=model, **replay(rows, stage))

    @api.get("/api/config")
    def config():
        return dict(
            engine=mode,
            schemas={c: schema(c) for c in EXTRA},
            required=REQUIRED,
            examples=json.loads((ROOT / "examples/products.json").read_text()),
        )

    @api.post("/api/import-check")
    def import_check(body: ImportSource):
        return inspect_source(body.source)

    @api.post("/api/jobs", status_code=202)
    def submit(
        batch: Batch,
        idempotency_key: str | None = Header(default=None, min_length=1, max_length=128),
    ):
        job = store.submit(batch.items, idempotency_key or uuid4().hex)
        wake.set()
        return {"id": job}

    @api.get("/api/jobs")
    def jobs():
        return store.jobs()

    @api.get("/api/job-history")
    def job_history(
        state: Literal[
            "all", "open", "pending", "review", "failed", "rejected", "approved"
        ] = "all",
        q: str = Query("", max_length=100),
        after: str | None = Query(None, pattern="^[a-f0-9]{32}$"),
        limit: int = Query(12, ge=1, le=100),
    ):
        return store.list_jobs(state, q, after, limit)

    @api.get("/api/jobs/{job}")
    def detail(job: str):
        return store.get(job)

    @api.get("/api/jobs/{job}/summary")
    def summary(job: str):
        return review_summary(store.get(job))

    @api.post("/api/items/{item}/corrections", status_code=202)
    def correct(item: int, body: Correction):
        job = store.correct(item, body.version, body.text)
        wake.set()
        return {"id": job}

    @api.get("/api/items/{item}/events")
    def events(item: int):
        return store.history(item)

    @api.post("/api/items/{item}/preview")
    def preview(item: int, body: Preview):
        return store.preview(item, **body.model_dump())

    @api.post("/api/items/{item}/decision")
    def decide(item: int, body: Decision):
        job = store.decide(item, **body.model_dump())
        wake.set()
        return {"id": job}

    @api.get("/api/jobs/{job}/reconciliation")
    def reconciliation(job: str):
        return store.reconciliation(job)

    @api.get("/api/jobs/{job}/evidence")
    def export_evidence(job: str):
        return JSONResponse(
            store.evidence_bundle(job),
            headers={
                "Content-Disposition": f'attachment; filename="evidence-{job}.json"',
                "Cache-Control": "private, no-store",
            },
        )

    @api.get("/api/jobs/{job}/export")
    def export(
        job: str,
        format: Literal["json", "csv"] = "json",
        scope: Literal["batch", "resolved"] = "batch",
    ):
        if scope == "resolved":
            rows = store.reconciliation(job, export=True)
            prefix = "resolved"
        else:
            rows = [
                {"id": r["id"], "类目": r["category"], **r["record"]["values"]}
                for r in store.get(job)["items"]
                if r["record"]
            ]
            if not rows:
                raise Conflict("还没有已入库商品")
            prefix = "products"
        headers = {"Content-Disposition": f'attachment; filename="{prefix}-{job}.{format}"'}
        if format == "json":
            return JSONResponse(rows, headers=headers)
        stream = StringIO()
        writer = csv.DictWriter(
            stream,
            fieldnames=(["原条目"] if scope == "resolved" else [])
            + ["id", "类目"]
            + COMMON
            + sum(EXTRA.values(), []),
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({k: safe_cell(str(v)) for k, v in row.items()})
        return Response(
            stream.getvalue().encode("utf-8-sig"),
            media_type="text/csv",
            headers=headers,
        )

    return api


app = create_app()
