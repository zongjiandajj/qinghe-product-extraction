"""Paired price stability with the same annotated product and one extra amount."""

import hashlib
import json

from jsonschema import Draft202012Validator

from app.diagnostics import replay
from app.domain import Item, parse, review_candidates, schema

MODELS = ("rules", "original", "varied", "hybrid")


def fingerprint(rows):
    data = json.dumps(rows, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()


def assess(row):
    item = Item(category=row["category"], text=row["text"])
    raw = review = None
    try:
        obj = parse(row["raw"])
        if Draft202012Validator(schema(item.category)).is_valid(obj):
            raw = obj
        checked = review_candidates(item, row["raw"])
        review = {k: part["quote"] for k, part in checked["evidence"].items()}
    except ValueError:
        pass
    gold = row["gold"]
    return dict(
        id=row["id"],
        route=row.get("route"),
        output=row["raw"],
        raw=raw,
        review=review,
        raw_ok=raw is not None and raw.get("价格") == gold.get("价格"),
        review_ok=review is not None and review.get("价格") == gold.get("价格"),
        exact=raw == gold,
    )


def summarize(inputs, archive, model):
    preds = archive["predictions"]
    if (
        archive["model"] != model
        or archive["inputs_sha256"] != fingerprint(inputs)
        or [p["id"] for p in preds] != [r["id"] for r in inputs]
        or any(set(p) - {"id", "raw", "ms", "route"} for p in preds)
    ):
        raise ValueError("归档与冻结输入不匹配")
    rows = [dict(row, **p) for row, p in zip(inputs, preds, strict=True)]
    pairs = []
    for a, b in zip(rows[::2], rows[1::2], strict=True):
        if (
            a["gold"] != b["gold"]
            or a["category"] != b["category"]
            or not b["text"].startswith(a["text"] + "；")
        ):
            raise ValueError("配对的类目、目标字段或正文发生变化")
        sides = [assess(a), assess(b)]
        pairs.append(
            dict(
                id=a["id"][:-1],
                text=a["text"],
                extra=b["text"][len(a["text"]) + 1 :],
                gold=a["gold"],
                sides=sides,
                raw_ok=all(s["raw_ok"] for s in sides),
                review_ok=all(s["review_ok"] for s in sides),
                exact=all(s["exact"] for s in sides),
                rejected=any(s["review"] is None for s in sides),
            )
        )

    def counts(group):
        return {
            key: sum(p[key] for p in group) for key in ("raw_ok", "review_ok", "exact", "rejected")
        }

    return dict(
        metrics=replay(rows, "raw")["total"],
        all=counts(pairs),
        priced=counts([p for p in pairs if "价格" in p["gold"]]),
        omitted=counts([p for p in pairs if "价格" not in p["gold"]]),
        rules=sum(row.get("route") == "rules" for row in rows) if model == "hybrid" else None,
        pairs=pairs,
    )


def report(folder):
    inputs = json.loads((folder / "inputs.json").read_text())
    if [r["id"] for r in inputs] != [f"D{i:02}{s}" for i in range(1, 13) for s in "ab"]:
        raise ValueError("缺少或重复配对样本")
    return {
        name: summarize(inputs, json.loads((folder / f"{name}.json").read_text()), name)
        for name in MODELS
    }
