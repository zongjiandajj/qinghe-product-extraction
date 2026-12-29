"""Hold product facts fixed while varying the order and validity of two quotes."""

import json
from collections import Counter
from pathlib import Path

from app.distractions import fingerprint
from app.domain import Item, review_candidates, rules
from app.spec_pairs import ARMS, assess

SIDES = ("first", "last", "conflict")
ROOT = Path(__file__).resolve().parents[1]


def cases():
    rows = []
    for line in (ROOT / "data/quote_order.jsonl").read_text().splitlines():
        group = json.loads(line)
        current = "售价：" + group["current"]
        second = "现价：" + group["other"]
        other = (
            second + "已作废"
            if group["label"] == "已作废"
            else group["label"] + "：" + group["other"]
        )
        for side, pair in zip(
            SIDES, [(current, other), (other, current), (current, second)], strict=True
        ):
            rows.append(
                dict(
                    id=group["id"] + "-" + side,
                    category=group["category"],
                    text="；".join((group["text"], *pair)),
                    field="价格",
                    target=None if side == "conflict" else group["current"],
                )
            )
    return rows


def summarize(batch):
    rows = cases()
    predictions = batch["predictions"]
    raw = {p["id"]: p["raw"] for p in predictions}
    if (
        len(raw) != len(predictions)
        or raw.keys() != {r["id"] for r in rows}
        or fingerprint(rows) != batch["inputs_sha256"]
    ):
        raise ValueError("实验输入或编号不符")
    details = {}
    for row in rows:
        key = row["id"]
        result = assess(row, raw[key])
        try:
            checked = review_candidates(Item(category=row["category"], text=row["text"]), raw[key])
            ready = not (checked["issues"] or checked["required_missing"])
        except ValueError:
            ready = False
        details[key] = {**result, "ready": ready}
    return dict(summary=aggregate(details), details=details)


def aggregate(details):
    rows = cases()
    groups = [r["id"].partition("-")[0] for r in rows[::3]]
    summary = {}
    for stage in ("raw", "review"):
        counts = Counter()
        for key in groups:
            a, b, c = [details[key + "-" + side][stage] for side in SIDES]
            bucket = (
                "both"
                if a == b == "correct"
                else "first_only"
                if a == "correct"
                else "last_only"
                if b == "correct"
                else "neither"
            )
            counts[bucket] += 1
            counts["conflict_" + c] += 1
            counts["all_three"] += int(a == b == c == "correct")
        summary[stage] = dict(counts)
    summary["conflict_ready"] = sum(details[k + "-conflict"]["ready"] for k in groups)
    summary["valid_ready"] = sum(details[k + "-" + t]["ready"] for k in groups for t in SIDES[:2])
    return summary


def report(folder):
    rows = cases()
    arms = {}
    for name, adapter in ARMS.items():
        batch = json.loads((folder / f"{name}.json").read_text())
        if (batch["model"], batch["adapter"], batch["device"]) != (
            name,
            adapter,
            "mps" if adapter else "cpu",
        ):
            raise ValueError("归档模型不匹配")
        replay = summarize(batch)
        # Archived reviews used the historical parser. Recount the original
        # judgments, then independently replay the raw outputs with today's code.
        archived = batch["details"]
        if (
            archived.keys() != replay["details"].keys()
            or any(archived[k]["raw"] != value["raw"] for k, value in replay["details"].items())
            or aggregate(archived) != batch["summary"]
        ):
            raise ValueError("归档判分不一致")
        arms[name] = dict(
            summary=batch["summary"],
            details=archived,
            output={p["id"]: p["raw"] for p in batch["predictions"]},
        )
    fresh = [
        dict(id=r["id"], raw=rules(Item(category=r["category"], text=r["text"]))) for r in rows
    ]
    arms["current"] = dict(
        **summarize(dict(predictions=fresh, inputs_sha256=fingerprint(rows))),
        output={p["id"]: p["raw"] for p in fresh},
    )
    return dict(rows=rows, arms=arms)
