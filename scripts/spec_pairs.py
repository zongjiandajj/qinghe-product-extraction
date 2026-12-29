"""Fixed one-field presence/absence interventions. Targets stay out of model inputs."""

import argparse
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from app.distractions import fingerprint
from app.domain import EXTRA, Item, parse, review_candidates, schema
from app.inference import engine
from scripts.dataset import read
from scripts.evaluate import predict_rows

ARMS = {
    "rules": "",
    "varied": "runs/wording/varied/best",
    "mention": "runs/wording/mention/step-192",
}


def cases():
    rows = []
    for case in read("spec_pairs"):
        field = EXTRA[case["category"]][0]
        for side in ("absent", "present"):
            text = case["text"] + (case["addition"] if side == "present" else "")
            item = Item(category=case["category"], text=text)
            rows.append(
                dict(
                    id=case["id"] + "-" + side,
                    **item.model_dump(),
                    field=field,
                    target=case["target"] if side == "present" else None,
                )
            )
    return rows


def assess(row, raw):
    item = Item(category=row["category"], text=row["text"])
    values = dict(raw=None, review=None)
    try:
        obj = parse(raw)
        if Draft202012Validator(schema(item.category)).is_valid(obj):
            values["raw"] = obj
        result = review_candidates(item, raw)
        values["review"] = {key: v["quote"] for key, v in result["evidence"].items()}
    except ValueError:
        pass
    outcomes = {}
    for stage, obj in values.items():
        if obj is None:
            outcome = "invalid"
        elif obj.get(row["field"]) == row["target"]:
            outcome = "correct"
        elif row["target"] is None:
            outcome = "false_fill"
        elif row["field"] not in obj:
            outcome = "miss"
        else:
            outcome = "wrong"
        outcomes[stage] = outcome
    return outcomes


def summarize(batch):
    rows = cases()
    predictions = batch["predictions"]
    by_id = {r["id"]: r["raw"] for r in predictions}
    if (
        batch["inputs_sha256"] != fingerprint(rows)
        or len(by_id) != len(predictions)
        or set(by_id) != {r["id"] for r in rows}
    ):
        raise ValueError("输入指纹或配对编号不符")
    details = {r["id"]: assess(r, by_id[r["id"]]) for r in rows}
    summary = {}
    for stage in ("raw", "review"):
        counts = {
            key: sum(r[stage] == key for r in details.values())
            for key in ("invalid", "false_fill", "miss", "wrong")
        }
        pairs = [
            case["id"]
            for case in read("spec_pairs")
            if all(
                details[case["id"] + "-" + side][stage] == "correct"
                for side in ("absent", "present")
            )
        ]
        summary[stage] = dict(paired=len(pairs), pairs=pairs, **counts)
    return dict(summary=summary, details=details)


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
