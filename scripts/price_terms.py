"""Evaluate a single-unit public listing price under explicit promotion conditions."""

import argparse
import json
from pathlib import Path

from app.distractions import fingerprint
from app.domain import Item, review_candidates
from app.inference import engine
from app.spec_pairs import ARMS, assess
from scripts.evaluate import predict_rows

SOURCE = Path(__file__).resolve().parents[1] / "data/price_terms.jsonl"
MODES = ("plain", "limited", "paired", "conflict")


def cases():
    rows = []
    for line in SOURCE.read_text().splitlines():
        product = json.loads(line)
        sale = "售价：" + product["base"]
        offer = "现价：" + product["offer"]
        term = product["term"]
        limited = term + offer if product["side"] == "before" else offer + "（" + term + "）"
        for mode, tail in zip(
            MODES, (sale, limited, sale + "；" + limited, sale + "；" + offer), strict=True
        ):
            rows.append(
                dict(
                    id=product["id"] + "-" + mode,
                    text=product["text"] + "；" + tail,
                    category=product["category"],
                    field="价格",
                    target=product["base"] if mode in ("plain", "paired") else None,
                )
            )
    return rows


def summarize(batch):
    rows = cases()
    raw = {p["id"]: p["raw"] for p in batch["predictions"]}
    if (
        len(raw) != len(batch["predictions"])
        or set(raw) != {r["id"] for r in rows}
        or batch["inputs_sha256"] != fingerprint(rows)
    ):
        raise ValueError("样本编号或实验输入不匹配")
    details = {}
    for row in rows:
        key = row["id"]
        scores = assess(row, raw[key])
        try:
            checked = review_candidates(Item(category=row["category"], text=row["text"]), raw[key])
            ready = not (checked["issues"] or checked["required_missing"])
        except ValueError:
            ready = False
        details[key] = dict(**scores, ready=ready)
    groups = sorted({k.split("-")[0] for k in details})
    summary = {}
    for stage in ("raw", "review"):
        summary[stage] = dict(
            complete=sum(
                all(details[f"{g}-{mode}"][stage] == "correct" for mode in MODES) for g in groups
            ),
            invalid=sum(v[stage] == "invalid" for v in details.values()),
            **{
                mode: sum(details[f"{g}-{mode}"][stage] == "correct" for g in groups)
                for mode in MODES
            },
        )
    summary["ready"] = {
        mode: sum(details[f"{g}-{mode}"]["ready"] for g in groups) for mode in MODES
    }
    summary["unsafe"] = [k for k, v in details.items() if v["ready"] and v["review"] != "correct"]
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
