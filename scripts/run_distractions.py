"""Run one arm at a time to avoid retaining several model copies on MPS."""

import argparse
import json
from pathlib import Path

from app.distractions import fingerprint
from app.inference import engine
from scripts.distractions import expand
from scripts.evaluate import predict_rows

CONFIG = {
    "rules": ("rules", ""),
    "original": ("adapter", "runs/wording/original/best"),
    "varied": ("adapter", "runs/wording/varied/best"),
    "hybrid": ("hybrid", "runs/wording/varied/best"),
}


def run(name, output):
    kind, adapter = CONFIG[name]
    rows = expand()
    stamp = fingerprint(rows)
    device = "mps" if adapter else "cpu"
    predict_rows(rows, engine(kind, "models/base", device, adapter))
    result = dict(
        model=name,
        adapter=adapter,
        device=device,
        inputs_sha256=stamp,
        predictions=[{k: r[k] for k in ("id", "raw", "ms", "route") if k in r} for r in rows],
    )
    output.mkdir(parents=True, exist_ok=True)
    (output / "inputs.json").write_text(json.dumps(expand(), ensure_ascii=False, indent=2) + "\n")
    (output / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("model", choices=CONFIG)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    run(args.model, args.out)
