"""Time the deployed selector and the same LoRA alone in a counterbalanced crossover."""

import argparse
import hashlib
import json
import math
import platform
import time
from pathlib import Path
from statistics import mean

from app.domain import Item
from app.inference import Hybrid, engine
from scripts.dataset import read
from scripts.evaluate import score


def summary(runs):
    groups = {}
    for mode in ["adapter", "hybrid"]:
        samples = [r for r in runs if r["mode"] == mode]
        times = sorted(r["ms"] for r in samples)
        groups[mode] = dict(
            calls=len(times),
            generations=sum(r["route"] == "adapter" for r in samples),
            mean_ms=round(mean(times), 3),
            p95_ms=times[math.ceil(0.95 * len(times)) - 1],
        )
    return groups


def benchmark(rows, adapter, sync=lambda: None):
    if not rows or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("样本缺失或编号重复")
    hybrid = Hybrid(adapter)
    modes = ("adapter", "hybrid")
    warmup = Item(category=rows[0]["category"], text=rows[0]["text"])
    adapter(warmup)
    hybrid(warmup)
    runs, predictions = [], {m: {} for m in modes}
    for lap in range(2):
        for i, row in enumerate(rows):
            item = Item(category=row["category"], text=row["text"])
            # Each sample has one AB and one BA pair. No prompt or output cache.
            for mode in modes if (i + lap) % 2 == 0 else modes[::-1]:
                sync()
                start = time.perf_counter_ns()
                route, predict = hybrid.select(item) if mode == "hybrid" else ("adapter", adapter)
                raw = predict(item)
                sync()
                elapsed = round((time.perf_counter_ns() - start) / 1e6, 3)
                identifier = row["id"]
                result = dict(route=route, raw=raw)
                if predictions[mode].setdefault(identifier, result) != result:
                    raise ValueError(f"{identifier} 的 {mode} 多轮结果不同，请单独报告每轮")
                runs.append(
                    dict(
                        lap=lap + 1,
                        id=identifier,
                        mode=mode,
                        route=route,
                        ms=elapsed,
                        sha256=hashlib.sha256(raw.encode()).hexdigest(),
                    )
                )
            print(lap + 1, row["id"], flush=True)
    # Score each distinct input once. Use current validation for both branches.
    metrics = {}
    for mode in modes:
        batch = [dict(r, **predictions[mode][r["id"]], ms=0) for r in rows]
        metrics[mode] = quality(batch)
    return dict(timing=summary(runs), quality=metrics, runs=runs)


def quality(rows):
    return {k: v for k, v in score(rows).items() if k not in {"mean_ms", "p95_ms"}}


if __name__ == "__main__":
    import torch

    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    adapter = engine("adapter", "models/base", "mps", "runs/wording/varied/best")
    result = benchmark(read("unseen"), adapter, torch.mps.synchronize)
    result["environment"] = dict(
        device="mps",
        system=platform.system(),
        arch=platform.machine(),
        torch=str(torch.__version__),
        checkpoint="varied/best",
        split="unseen",
    )
    args.out.parent.mkdir(exist_ok=True, parents=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(result["timing"])
