"""Compare the same public unit price with bulk and restricted alternatives."""

import argparse
import json
from pathlib import Path

from app.distractions import fingerprint
from app.inference import engine
from app.price_terms import score_cases
from app.spec_pairs import ARMS
from app.unit_prices import MODES, cases
from scripts.evaluate import predict_rows


def run(name, out):
    adapter = ARMS[name]
    device = "mps" if adapter else "cpu"
    model = engine("adapter" if adapter else "rules", "models/base", device, adapter)
    rows = cases()
    inputs = [{k: r[k] for k in ("id", "category", "text")} for r in rows]
    batch = dict(
        model=name,
        adapter=adapter,
        device=device,
        inputs_sha256=fingerprint(rows),
        predictions=predict_rows(inputs, model),
    )
    batch.update(score_cases(batch, rows, MODES))
    print(batch["summary"])
    out.mkdir(parents=True, exist_ok=True)
    with (out / f"{name}.json").open("x") as f:
        json.dump(batch, f, ensure_ascii=False, indent=2)
        f.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=ARMS)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    run(args.model, args.out)
