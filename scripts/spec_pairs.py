"""Fixed one-field presence/absence interventions. Targets stay out of model inputs."""

import argparse
import json
from pathlib import Path

from app.distractions import fingerprint
from app.inference import engine
from app.spec_pairs import ARMS, cases, summarize
from scripts.evaluate import predict_rows


def run(name, out):
    rows = cases()
    adapter = ARMS[name]
    device = "mps" if adapter else "cpu"
    predict = engine("adapter" if adapter else "rules", "models/base", device, adapter)
    inputs = [{k: r[k] for k in ("id", "category", "text")} for r in rows]
    predictions = predict_rows(inputs, predict)
    batch = dict(
        model=name,
        adapter=adapter,
        device=device,
        inputs_sha256=fingerprint(rows),
        predictions=[{k: r[k] for k in ("id", "raw", "ms")} for r in predictions],
    )
    batch.update(summarize(batch))
    print(batch["summary"])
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
