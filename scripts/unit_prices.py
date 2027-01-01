"""Compare the same public unit price with bulk and restricted alternatives."""

import argparse
import json
from pathlib import Path

from app.distractions import fingerprint
from app.inference import engine
from app.price_terms import score_cases
from app.spec_pairs import ARMS
from scripts.evaluate import predict_rows

SOURCE = Path(__file__).resolve().parents[1] / "data/unit_prices.jsonl"
MODES = ("plain", "unit", "bulk", "restricted")


def cases():
    rows = []
    for i, line in enumerate(SOURCE.read_text().splitlines()):
        p = json.loads(line)
        base = p["base"] + "；售价" + ("：" if i % 2 == 0 else "") + p["price"]
        for mode, suffix in zip(
            MODES, ("", p["unit"], p["bulk"], p["unit"] + p["term"]), strict=True
        ):
            rows.append(
                dict(
                    id=p["id"] + "-" + mode,
                    category=p["category"],
                    text=base + suffix,
                    field="价格",
                    target=p["price"] if mode in ("plain", "unit") else None,
                )
            )
    return rows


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
