"""Replay archived predictions without loading weights or editing the source files."""

from collections import Counter

from app.domain import Item, inspect, parse


def classify(gold, predicted):
    """One exclusive outcome per key. A wrong value consumes both denominators."""
    for key in sorted(gold.keys() | predicted.keys()):
        if key not in gold:
            result = "extra"
        elif key not in predicted:
            result = "missing"
        elif gold[key] == predicted[key]:
            result = "correct"
        else:
            result = "wrong"
        yield {
            "field": key,
            "result": result,
            "expected": gold.get(key),
            "actual": predicted.get(key),
        }


def aggregate(counts):
    correct = counts["correct"]
    gold = correct + counts["wrong"] + counts["missing"]
    predicted = correct + counts["wrong"] + counts["extra"]
    return {
        "correct": correct,
        "wrong": counts["wrong"],
        "missing": counts["missing"],
        "extra": counts["extra"],
        "gold": gold,
        "predicted": predicted,
        "f1": round(2 * correct / (gold + predicted), 5) if gold + predicted else None,
    }


def replay(rows, stage):
    if stage not in ("raw", "validated"):
        raise ValueError("未知校验阶段")
    totals = Counter()
    fields = {}
    samples = []
    for row in rows:
        issues = []
        predicted = {}
        try:
            if stage == "raw":
                raw = parse(row["raw"])
                if isinstance(raw, dict):
                    predicted = raw
                else:
                    issues.append("输出不是 JSON 对象")
            else:
                item = Item(category=row["category"], text=row["text"])
                report = inspect(item, row["raw"])
                predicted = {k: v["quote"] for k, v in report["evidence"].items()}
                issues = report["issues"]
        except ValueError as exc:
            issues = [str(exc)]
        details = list(classify(row["gold"], predicted))
        for detail in details:
            key, result = detail["field"], detail["result"]
            fields.setdefault(key, Counter())[result] += 1
            totals[result] += 1
        samples.append(dict(id=row["id"], details=details, issues=issues))
    return {
        "stage": stage,
        "total": aggregate(totals),
        "fields": [{"field": key, **aggregate(counts)} for key, counts in sorted(fields.items())],
        "samples": samples,
    }
