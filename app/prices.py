"""Paired price interventions. An unreadable result is never a correct omission."""

import json

from app.domain import Item, inspect, parse, review_candidates

PRICE = "价格"


def _prediction(row, stage):
    try:
        if stage != "raw":
            check = inspect if stage == "validated" else review_candidates
            checked = check(Item(category=row["category"], text=row["text"]), row["raw"])
            return {k: v["quote"] for k, v in checked["evidence"].items()}
        obj = parse(row["raw"])
        if isinstance(obj, dict) and all(isinstance(v, str) and v.strip() for v in obj.values()):
            return obj
    except ValueError:
        pass
    return None


def _attributes(obj):
    return {k: v for k, v in obj.items() if k != PRICE}


def compare(rows, stage):
    if stage not in ("raw", "validated", "review"):
        raise ValueError("未知阶段")
    index = {r["id"]: r for r in rows}
    keys = sorted({k[:-1] for k in index})
    if not rows or len(index) != len(rows) or set(index) != {k + s for k in keys for s in "ab"}:
        raise ValueError("样本编号重复或缺少配对")
    pairs = []
    for key in keys:
        a, b = (index[key + side] for side in "ab")
        if (
            a["category"] != b["category"]
            or _attributes(a["gold"]) != _attributes(b["gold"])
            or a["gold"].get(PRICE) == b["gold"].get(PRICE)
            or PRICE not in a["gold"]
            or a["text"] == b["text"]
        ):
            raise ValueError("配对必须只改变售价标注")
        sides = []
        for row in (a, b):
            values = _prediction(row, stage)
            expected = row["gold"].get(PRICE)
            actual = values.get(PRICE) if values is not None else None
            sides.append(
                dict(
                    text=row["text"],
                    expected=expected,
                    actual=actual,
                    valid=values is not None,
                    correct=values is not None and expected == actual,
                    fields=values,
                    raw=row["raw"],
                )
            )
        before, after = (side["fields"] for side in sides)
        drift = None
        if before is not None and after is not None:
            drift = sorted(
                k for k in (before.keys() | after.keys()) - {PRICE} if before.get(k) != after.get(k)
            )
        pairs.append(
            dict(
                id=key,
                name=a["gold"]["商品名称"],
                sides=sides,
                correct=all(side["correct"] for side in sides),
                drift=drift,
            )
        )
    comparable = sum(pair["drift"] is not None for pair in pairs)
    return dict(
        pairs=pairs,
        total=len(pairs),
        correct=sum(p["correct"] for p in pairs),
        comparable=comparable,
        drift=sum(bool(p["drift"]) for p in pairs),
        invalid=len(pairs) - comparable,
    )


def report(folder):
    results = {}

    for kind in ("rules", "base", "adapter"):
        payload = json.loads((folder / f"pairs-{kind}.json").read_text())
        rows = payload["rows"]
        source = {r["id"]: (r["category"], r["text"], r["gold"]) for r in rows}
        if kind == "rules":
            reference = source
        if payload["kind"] != kind or source != reference:
            raise ValueError("实验输入或模型名称不一致")
        results[kind] = {stage: compare(rows, stage) for stage in ("raw", "validated", "review")}
    return results
