"""Summarise a batch snapshot without copying supplier text or approved values."""

from collections import Counter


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
        rows.append(
            dict(
                id=item["id"],
                position=position,
                category=item["category"],
                status=status,
                kind=kind,
                model=item["model"],
                changes=diff,
            )
        )
    comparable = counts["unchanged"] + counts["edited"]
    return dict(
        job=job["id"],
        total=len(rows),
        counts=counts,
        approved=comparable + counts["manual"],
        comparable=comparable,
        edit_rate=round(counts["edited"] / comparable, 5) if comparable else None,
        fields=dict(fields.most_common()),
        rows=rows,
    )
