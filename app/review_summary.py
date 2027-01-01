"""Summarise a batch snapshot without copying supplier text or approved values."""

from collections import Counter

from app.domain import REQUIRED, schema

STEPS = ("confirm", "boundary", "missing", "conflict", "inspect", "retry", "manual", "waiting")


def next_review(item):
    """Select one queue per open row and include only public field names."""
    if item["status"] in ("queued", "running"):
        return "waiting", []
    if item["status"] == "failed":
        return ("retry" if item["attempts"] < 3 else "manual"), []
    report = item["report"] or {}
    if item["status"] != "review" or not report or item["error"]:
        return "inspect", []
    allowed = schema(item["category"])["properties"]
    conflicts = [k for k in allowed if report.get("conflicts", {}).get(k)]
    missing = [
        k
        for k in REQUIRED[item["category"]]
        if k not in report.get("evidence", {}) or k in report.get("required_missing", [])
    ]
    if conflicts:
        return "conflict", conflicts
    if report.get("issues") or report.get("conflicts"):
        return "inspect", missing
    if missing:
        return "missing", missing
    if report.get("name_boundary"):
        return "boundary", ["品牌", "商品名称"]
    return "confirm", []


def changes(report, record):
    before = {k: span["quote"] for k, span in report["evidence"].items()}
    after = {k: span["quote"] for k, span in record["evidence"].items()}
    return {
        "added": sorted(after.keys() - before.keys()),
        "removed": sorted(before.keys() - after.keys()),
        "changed": sorted(k for k in before.keys() & after.keys() if before[k] != after[k]),
    }


def review_summary(job):
    counts = dict(unchanged=0, edited=0, manual=0, rejected=0, open=0)
    fields = Counter()
    pending = dict.fromkeys(STEPS, 0)
    rows = []
    for position, item in enumerate(job["items"], 1):
        status = item["status"]
        diff = {}
        if status == "approved":
            # Failed extraction can leave an empty inspection report. It is not a candidate.
            if item["error"] or not item["report"]:
                kind = "manual"
            else:
                diff = changes(item["report"], item["record"])
                kind = "edited" if any(diff.values()) else "unchanged"
                for names in diff.values():
                    fields.update(names)
        elif status == "rejected":
            kind = "rejected"
        else:
            kind = "open"
        counts[kind] += 1
        work = {}
        if kind == "open":
            step, attention = next_review(item)
            pending[step] += 1
            work = dict(next_review=step, attention=attention)
        rows.append(
            dict(
                id=item["id"],
                position=position,
                category=item["category"],
                status=status,
                kind=kind,
                model=item["model"],
                changes=diff,
                **work,
            )
        )
    comparable = counts["unchanged"] + counts["edited"]
    return dict(
        job=job["id"],
        total=len(rows),
        counts=counts,
        pending=pending,
        approved=comparable + counts["manual"],
        comparable=comparable,
        edit_rate=round(counts["edited"] / comparable, 5) if comparable else None,
        fields=dict(fields.most_common()),
        rows=rows,
    )
