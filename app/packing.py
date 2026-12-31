"""Replay controlled changes in packaging and delivery on the same product."""

import json
import math
from pathlib import Path

from app.distractions import fingerprint
from app.domain import EXTRA, Item, contract_errors, parse, review_candidates, rules
from app.inference import Hybrid
from app.spec_pairs import ARMS

SOURCE = Path(__file__).resolve().parents[1] / "data/packing.jsonl"
MODES = ("plain", "delivery", "pack", "both")


def cases():
    rows = []
    for index, line in enumerate(SOURCE.read_text().splitlines()):
        p = json.loads(line)
        key = EXTRA[p["category"]][0]
        base = {"商品名称": p["name"], "品类": p["kind"], key: p["spec"], "价格": p["price"]}
        tagged = index % 4 < 2
        source = "；".join(k + "：" + v for k, v in base.items())
        if not tagged:
            source = f"{p['name']}，品类是{p['kind']}，{key}{p['spec']}，售价{p['price']}"
        packaging = ("包装：" if tagged else "采用") + p["pack"] + ("" if tagged else "包装")
        for mode in MODES:
            parts = [source]
            expected = dict(base)
            if mode in ("pack", "both"):
                parts.append(packaging)
                expected["包装"] = p["pack"]
            if mode in ("delivery", "both"):
                parts.insert(1 if index % 2 else len(parts), p["delivery"])
            rows.append(
                dict(
                    id=p["id"] + "-" + mode,
                    category=p["category"],
                    text="；".join(parts),
                    expected=expected,
                    style="tagged" if tagged else "prose",
                )
            )
    return rows


def score(row, raw):
    item = Item(category=row["category"], text=row["text"])
    expected = row["expected"]
    try:
        obj = parse(raw)
        literal = obj if not contract_errors(item.category, obj) else None
    except ValueError:
        literal = None
    try:
        check = review_candidates(item, raw)
        fields = {key: v["quote"] for key, v in check["evidence"].items()}
        ready = not check["issues"] and not check["required_missing"]
        issues = check["issues"] + ["缺少必填项 " + k for k in check["required_missing"]]
    except ValueError as exc:
        fields, ready, issues = None, False, [str(exc)]
    different = sorted(
        k
        for k in expected.keys() | (fields or {}).keys()
        if expected.get(k) != (fields or {}).get(k)
    )
    return dict(
        raw=raw,
        fields=fields,
        issues=issues,
        different=different,
        literal=literal == expected,
        exact=fields == expected,
        valid=literal is not None,
        ready=ready,
        packing=fields is not None and fields.get("包装") == expected.get("包装"),
        false_fill=fields is not None and "包装" in fields and "包装" not in expected,
        ready_exact=ready and fields == expected,
        ready_wrong=ready and fields != expected,
    )


def summary(scores):
    metrics = (
        "literal",
        "exact",
        "ready",
        "ready_exact",
        "ready_wrong",
        "packing",
        "false_fill",
        "valid",
    )
    counts = {k: sum(r[k] for r in scores.values()) for k in metrics}
    groups = {key.split("-")[0] for key in scores}
    counts["complete"] = sum(
        all(scores[g + "-" + mode]["ready_exact"] for mode in MODES) for g in groups
    )
    return counts


def validate(batch, name, rows):
    if (batch["model"], batch["adapter"], batch["device"], batch["inputs_sha256"]) != (
        name,
        ARMS[name],
        "mps" if ARMS[name] else "cpu",
        fingerprint(rows),
    ):
        raise ValueError("实验配置或输入指纹不一致")
    expected = {r["id"]: (r["category"], r["text"]) for r in rows}
    outputs = {}
    for pred in batch["predictions"]:
        key = pred["id"]
        if (
            key in outputs
            or expected.get(key) != (pred["category"], pred["text"])
            or not isinstance(pred["raw"], str)
            or type(pred["ms"]) not in (float, int)
            or not math.isfinite(pred["ms"])
            or pred["ms"] < 0
        ):
            raise ValueError("包装实验预测与输入不匹配")
        outputs[key] = pred["raw"]
    if outputs.keys() != expected.keys():
        raise ValueError("包装实验缺少预测")
    return outputs


def report(folder):
    rows = cases()
    routes = {}
    direct = {}
    for row in rows:
        item = Item(category=row["category"], text=row["text"])
        route, reason = Hybrid.decision(item)
        routes[row["id"]] = dict(route=route, reason=reason)
        if route == "rules":
            direct[row["id"]] = rules(item)
    arms = {}
    for name, adapter in ARMS.items():
        batch = json.loads((folder / f"{name}.json").read_text())
        predictions = validate(batch, name, rows)
        variants = {name: predictions}
        if adapter:
            variants[name + "_hybrid"] = predictions | direct
        for arm, raw in variants.items():
            scores = {r["id"]: score(r, raw[r["id"]]) for r in rows}
            sections = {
                style: summary({r["id"]: scores[r["id"]] for r in rows if r["style"] == style})
                for style in ("tagged", "prose")
            }
            arms[arm] = dict(summary=summary(scores), sections=sections, scores=scores)
    return dict(rows=rows, arms=arms, routes=routes, inputs_sha256=fingerprint(rows))
