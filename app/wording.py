"""Recompute paired raw extraction metrics. Never read weights or the operational store."""

import json
from collections import Counter

from jsonschema import Draft202012Validator

from app.diagnostics import replay
from app.domain import parse, schema

MODELS = ("rules", "base", "mps", "original", "varied")
GROUPS = ("alias", "prose", "omit")


def omit_ok(row):
    """Reject malformed or out-of-contract objects, including nonstandard price keys."""
    if row["group"] != "omit":
        return None
    try:
        obj = parse(row["raw"])
    except ValueError:
        return False
    return Draft202012Validator(schema(row["category"])).is_valid(obj) and "价格" not in obj


def stats(rows):
    total = replay(rows, "raw")["total"]
    filtered = [row for row in rows if row["group"] == "omit"]
    return dict(
        total, n=len(rows), omitted=sum(omit_ok(row) for row in filtered) if filtered else None
    )


def compare(archives):
    samples = {}
    tables = {}
    reference = None
    for model in MODELS:
        rows = archives[model]["rows"]
        source = {r["id"]: {k: r[k] for k in ("group", "text", "category", "gold")} for r in rows}
        if (
            not source
            or len(rows) != len(source)
            or (reference is not None and reference != source)
        ):
            raise ValueError("实验记录缺失、重复或输入和标注不一致")
        reference = source
        if set(r["group"] for r in rows) != set(GROUPS):
            raise ValueError("实验分组不完整")
        tables[model] = {"all": stats(rows)}
        for group in GROUPS:
            tables[model][group] = stats([r for r in rows if r["group"] == group])
        for row in rows:
            sample = samples.setdefault(
                row["id"], dict(source[row["id"]], id=row["id"], outputs={})
            )
            result = replay([row], "raw")
            detail = result["samples"][0]
            sample["outputs"][model] = dict(
                raw=row["raw"],
                metrics=result["total"],
                omitted=omit_ok(row),
                issues=detail["issues"],
                errors=[item for item in detail["details"] if item["result"] != "correct"],
            )
    counts = Counter()
    for item in samples.values():
        a, b = [item["outputs"][k]["metrics"] for k in ("original", "varied")]
        # Compare exact ratios before rounding. Every sample has at least one gold field.
        diff = b["correct"] * (a["gold"] + a["predicted"]) - a["correct"] * (
            b["gold"] + b["predicted"]
        )
        item["movement"] = "up" if diff > 0 else "down" if diff < 0 else "same"
        counts[item["movement"]] += 1
    return dict(
        tables=tables,
        movements={k: counts[k] for k in ("up", "same", "down")},
        samples=sorted(samples.values(), key=lambda row: row["id"]),
    )


def report(root):
    return compare({k: json.loads((root / f"wording-{k}.json").read_text()) for k in MODELS})
