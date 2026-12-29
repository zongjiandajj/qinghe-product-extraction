"""Compare two fixed-step LoRA outputs by field, ignoring JSON key order."""

import json
from collections import Counter

from app.diagnostics import replay

SIZES = {"unseen": 30, "test": 12, "challenge": 9, "forms": 36}


def arm(batch, name, size):
    rows = batch["rows"]
    index = {row["id"]: row for row in rows}
    if len(index) != size or len(rows) != size:
        raise ValueError("实验样本数量不符或编号重复")
    metrics = replay(rows, "raw")
    details = {sample["id"]: sample for sample in metrics["samples"]}
    results = {}
    for key, row in index.items():
        result = details[key]
        counts = Counter(x["result"] for x in result["details"])
        issues = result["issues"]
        correct = counts["correct"]
        predicted = correct + counts["extra"] + counts["wrong"]
        results[key] = dict(
            raw=row["raw"],
            issues=issues,
            correct=correct,
            predicted=predicted,
            exact=not issues and correct == predicted == len(row["gold"]),
            errors=[d for d in result["details"] if d["result"] != "correct"],
        )
    total = metrics["total"]
    if batch["metrics"]["raw"]["f1"] != total["f1"]:
        raise ValueError(f"{name} 的归档分数与原始输出不符")
    return (
        index,
        results,
        dict(
            total,
            exact=sum(r["exact"] for r in results.values()),
            invalid=sum(bool(r["issues"]) for r in results.values()),
        ),
    )


def paired(split, baseline, trial):
    size = SIZES[split]
    for name, batch, adapter in (
        ("varied", baseline, "runs/wording/varied/best"),
        ("mention", trial, "runs/wording/mention/step-192"),
    ):
        if batch["settings"] != dict(
            kind="adapter", base="models/base", device="mps", adapter=adapter, split=split
        ):
            raise ValueError(f"{name} 检查点或数据集不匹配")
    left, before, reference = arm(baseline, "varied", size)
    right, after, experiment = arm(trial, "mention", size)
    if left.keys() != right.keys():
        raise ValueError("样本编号不一致")
    movements = Counter()
    samples = []
    for key in sorted(left):
        row, peer = left[key], right[key]
        if any(row[k] != peer[k] for k in ("category", "text", "gold")):
            raise ValueError("两次推理的输入或标注不同")
        a, b = before[key], after[key]
        n = len(row["gold"])
        delta = b["correct"] * (n + a["predicted"]) - a["correct"] * (n + b["predicted"])
        move = "up" if delta > 0 else "down" if delta < 0 else "same"
        movements[move] += 1
        samples.append(
            dict(
                id=key,
                category=row["category"],
                text=row["text"],
                gold=row["gold"],
                before=a,
                after=b,
                movement=move,
            )
        )
    return dict(
        size=size,
        before=reference,
        after=experiment,
        samples=samples,
        movements={m: movements[m] for m in ("up", "same", "down")},
    )


def report(folder):
    def load(path):
        return json.loads(path.read_text())

    base = folder / "wording" / "varied"
    mention = folder / "wording" / "mention"
    left, right = load(base / "run.json"), load(mention / "run.json")
    if (
        left["config"]["steps"] != 192
        or int((base / "best_step.txt").read_text()) != 192
        or right != dict(left, config=dict(left["config"], target_order="mention"), save_step=192)
    ):
        raise ValueError("训练记录不满足等步数对照条件")
    groups = {}
    for split in SIZES:
        src = folder / "wording-varied.json" if split == "unseen" else base / f"{split}.json"
        groups[split] = paired(split, load(src), load(mention / f"{split}.json"))
    return dict(step=192, trainable=left["trainable"], groups=groups)
