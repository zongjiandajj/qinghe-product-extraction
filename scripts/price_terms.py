"""Evaluate a single-unit public listing price under explicit promotion conditions."""

import argparse
import json
from pathlib import Path

from app.distractions import fingerprint
from app.inference import engine
from app.price_terms import MODES, cases, score_cases
from app.spec_pairs import ARMS
from scripts.evaluate import predict_rows

SCOPE_MODES = ("plain", "limit", "delivery")


def scope_cases():
    rows = []
    path = Path(__file__).resolve().parents[1] / "data/price_scope.jsonl"
    for line in path.read_text().splitlines():
        group = json.loads(line)
        source = group["text"] + "；售价：" + group["price"]
        for mode in SCOPE_MODES:
            tail = "" if mode == "plain" else group["break"] + group[mode]
            rows.append(
                dict(
                    id=group["id"] + "-" + mode,
                    category=group["category"],
                    text=source + tail,
                    field="价格",
                    target=None if mode == "limit" else group["price"],
                )
            )
    return rows


def run(name, out, scope=False):
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.json"
    if path.exists():
        raise FileExistsError(path)
    rows, modes = (scope_cases(), SCOPE_MODES) if scope else (cases(), MODES)
    adapter = ARMS[name]
    device = "mps" if adapter else "cpu"
    model = engine("adapter" if adapter else "rules", "models/base", device, adapter)
    batch = dict(model=name, adapter=adapter, device=device, inputs_sha256=fingerprint(rows))
    inputs = [{k: r[k] for k in ("id", "category", "text")} for r in rows]
    batch["predictions"] = [
        {k: r[k] for k in ("id", "raw", "ms")} for r in predict_rows(inputs, model)
    ]
    batch.update(score_cases(batch, rows, modes))
    print(batch["summary"])
    with path.open("x") as stream:
        json.dump(batch, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=ARMS)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scope", action="store_true", help="跨句条件与配送福利对照")
    args = parser.parse_args()
    run(args.model, args.out, args.scope)
