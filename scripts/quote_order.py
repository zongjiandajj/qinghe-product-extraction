"""Hold product facts fixed while varying the order and validity of two quotes."""

import argparse
import json
from collections import Counter
from pathlib import Path

from app.distractions import fingerprint
from app.domain import Item, review_candidates
from app.inference import engine
from app.spec_pairs import ARMS, assess
from scripts.evaluate import predict_rows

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
    return dict(summary=summary, details=details)


def run(name, out):
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.json"
    if path.exists():
        raise FileExistsError(path)
    rows = cases()
    adapter = ARMS[name]
    device = "mps" if adapter else "cpu"
    model = engine("adapter" if adapter else "rules", "models/base", device, adapter)
    batch = dict(model=name, adapter=adapter, device=device, inputs_sha256=fingerprint(rows))
    inputs = [{k: r[k] for k in ("id", "category", "text")} for r in rows]
    batch["predictions"] = [
        {k: r[k] for k in ("id", "raw", "ms")} for r in predict_rows(inputs, model)
    ]
    batch.update(summarize(batch))
    print(batch["summary"])
    with path.open("x") as stream:
        json.dump(batch, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=ARMS)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.model, args.out)
