"""Frozen 2×2 intervention: physical packaging and freight benefit."""

import argparse
import json
from pathlib import Path

from app.distractions import fingerprint
from app.inference import engine
from app.packing import cases
from app.spec_pairs import ARMS
from scripts.evaluate import predict_rows


def run(name, out):
    rows = cases()
    adapter = ARMS[name]
    device = "mps" if adapter else "cpu"
    model = engine("adapter" if adapter else "rules", "models/base", device, adapter)
    inputs = [{k: r[k] for k in ("id", "category", "text")} for r in rows]
    batch = dict(
        model=name,
        adapter=adapter,
        device=device,
        inputs_sha256=fingerprint(rows),
        predictions=predict_rows(inputs, model),
    )
    out.mkdir(parents=True, exist_ok=True)
    with (out / f"{name}.json").open("x") as stream:
        json.dump(batch, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=ARMS)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.model, args.out)
