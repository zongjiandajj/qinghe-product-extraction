"""Evaluate a single-unit public listing price under explicit promotion conditions."""

import argparse
import json
from pathlib import Path

from app.distractions import fingerprint
from app.inference import engine
from app.price_terms import cases, summarize
from app.spec_pairs import ARMS
from scripts.evaluate import predict_rows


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
