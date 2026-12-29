"""Fixed one-field presence/absence interventions. Targets stay out of model inputs."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from app.distractions import fingerprint
from app.domain import EXTRA, Item, contract_errors, parse, review_candidates, schema

ARMS = {
    "rules": "",
    "varied": "runs/wording/varied/best",
    "mention": "runs/wording/mention/step-192",
}


def inputs():
    path = Path(__file__).resolve().parents[1] / "data/spec_pairs.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if len(rows) != 12 or len({r["id"] for r in rows}) != 12:
        raise ValueError("规格实验编号缺失或重复")
    return rows


def cases():
    rows = []
    for case in inputs():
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


def inspect_output(row, raw):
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
    return values


def assess(row, raw):
    values = inspect_output(row, raw)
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
            for case in inputs()
            if all(
                details[case["id"] + "-" + side][stage] == "correct"
                for side in ("absent", "present")
            )
        ]
        summary[stage] = dict(paired=len(pairs), pairs=pairs, **counts)
    return dict(summary=summary, details=details)


def report(folder):
    groups = inputs()
    rows = cases()
    arms = {}
    for name, adapter in ARMS.items():
        batch = json.loads((folder / f"{name}.json").read_text())
        if (
            batch["model"] != name
            or batch["adapter"] != adapter
            or batch["device"] != ("mps" if adapter else "cpu")
        ):
            raise ValueError("模型或检查点不符")
        scores = summarize(batch)
        if any(batch[key] != scores[key] for key in scores):
            raise ValueError("原始输出与归档计分不一致")
        raw = {r["id"]: r["raw"] for r in batch["predictions"]}
        details = {}
        for row in rows:
            key = row["id"]
            values = inspect_output(row, raw[key])
            try:
                problems = contract_errors(row["category"], parse(raw[key]))
            except ValueError:
                problems = ["JSON 解析失败或字段重复"]
            details[key] = dict(
                problems=problems,
                output=raw[key],
                **{
                    stage: dict(
                        status=scores["details"][key][stage],
                        value=obj.get(row["field"]) if obj is not None else None,
                    )
                    for stage, obj in values.items()
                },
            )
        arms[name] = dict(summary=scores["summary"], details=details)
    return dict(groups=[dict(g, field=EXTRA[g["category"]][0]) for g in groups], arms=arms)
