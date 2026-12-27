"""Measure raw model output separately from the deterministic validation layer."""

import argparse
import json
import math
import time
from collections import Counter
from pathlib import Path

from app.domain import Item, clean, inspect, parse
from app.inference import REPO, Hybrid, engine
from scripts.dataset import read


def score(rows):
    counts = Counter()
    latencies = []
    for row in rows:
        gold = row["gold"]
        item = Item(category=row["category"], text=row["text"])
        counts["gold"] += len(gold)
        latencies.append(row["ms"])
        try:
            obj = parse(row["raw"])
            counts["json"] += 1
        except ValueError:
            obj = None
        pred = obj if isinstance(obj, dict) else {}
        counts["predicted"] += len(pred)
        counts["correct"] += sum(k in gold and gold[k] == v for k, v in pred.items())
        counts["unsupported"] += sum(
            not isinstance(v, str) or not clean(v) or clean(v) not in clean(item.text)
            for v in pred.values()
        )
        counts["absent"] += len(pred.keys() - gold.keys())
        try:
            checked = inspect(item, row["raw"])
            counts["schema"] += 1
            kept = {k: v["quote"] for k, v in checked["evidence"].items()}
        except ValueError:
            kept = {}
        counts["kept"] += len(kept)
        counts["kept_correct"] += sum(gold.get(k) == v for k, v in kept.items())
    n = len(rows)

    def rate(num, den):
        return round(num / den, 5) if den else None

    def metrics(correct, predicted):
        return {
            "precision": rate(correct, predicted),
            "recall": rate(correct, counts["gold"]),
            "f1": rate(2 * correct, predicted + counts["gold"]),
        }

    return dict(
        samples=n,
        counts=dict(counts),
        raw=metrics(counts["correct"], counts["predicted"]),
        validated=metrics(counts["kept_correct"], counts["kept"]),
        json_rate=rate(counts["json"], n),
        schema_rate=rate(counts["schema"], n),
        hallucination_rate=rate(counts["absent"], counts["predicted"]),
        unsupported_rate=rate(counts["unsupported"], counts["predicted"]),
        mean_ms=round(sum(latencies) / n, 2),
        p95_ms=sorted(latencies)[math.ceil(n * 0.95) - 1],
    )


def predict_rows(rows, predict):
    for row in rows:
        item = Item(category=row["category"], text=row["text"])
        start = time.perf_counter()
        if isinstance(predict, Hybrid):
            row["route"], run = predict.select(item)
            row["raw"] = run(item)
        else:
            row["raw"] = predict(item)
        row["ms"] = round((time.perf_counter() - start) * 1000, 2)
        print(row["id"], row["ms"], flush=True)
    return rows


def evaluate(args):
    rows = read(args.split)
    predict_rows(rows, engine(args.kind, args.base, args.device, args.adapter))
    report = dict(
        settings={k: str(v) for k, v in vars(args).items() if k != "out"},
        metrics=score(rows),
        rows=rows,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(report["metrics"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--kind", choices=["base", "rules", "adapter", "hybrid"], required=True)
    p.add_argument("--base", default=REPO)
    p.add_argument("--adapter", default="")
    p.add_argument("--device", default="cpu")
    p.add_argument(
        "--split", choices=["validation", "test", "challenge", "forms", "unseen"], default="test"
    )
    p.add_argument("--out", required=True, type=Path)
    evaluate(p.parse_args())
