"""Paired sensitivity and review risks. Read only the frozen synthetic experiment."""

import json
from collections import defaultdict
from pathlib import Path
from random import Random
from statistics import quantiles

from app.domain import REQUIRED, Item, review_candidates
from app.forms import FORMS
from app.target_order import report


def clusters(split, samples):
    grouped = defaultdict(list)
    for row in samples:
        key = row["id"]
        if split == "forms":
            key = key.partition("-")[0]
        grouped[key].append(row)
    if split == "forms":
        for key, group in grouped.items():
            if (
                len(group) != len(FORMS)
                or {r["id"] for r in group} != {f"{key}-{form}" for form in FORMS}
                or any(
                    r["gold"] != group[0]["gold"] or r["category"] != group[0]["category"]
                    for r in group
                )
            ):
                raise ValueError("同品改写缺少配对或标注不一致")
    return {k: grouped[k] for k in sorted(grouped)}


def totals(rows):
    # Numerator and denominator of each arm's micro-F1, including parse failures.
    return tuple(
        x
        for side in ("before", "after")
        for x in (
            2 * sum(r[side]["correct"] for r in rows),
            sum(r[side]["predicted"] + len(r["gold"]) for r in rows),
        )
    )


def delta(draw):
    a, b, c, d = map(sum, zip(*draw, strict=True))
    return 100 * (c / d - a / b)


def sensitivity(groups, draws=10000, seed=42):
    if len(groups) < 2 or draws < 2:
        raise ValueError("至少需要两组及两次抽样")
    units = {key: totals(group) for key, group in sorted(groups.items())}
    values = list(units.values())
    rng = Random(seed)
    # Resample the same unit indices for both models, keeping all its variants.
    distribution = [delta(rng.choices(values, k=len(values))) for _ in range(draws)]
    cuts = quantiles(distribution, n=40, method="inclusive")
    omitted = {k: round(delta([v for j, v in units.items() if j != k]), 4) for k in units}
    return dict(
        units=len(units),
        draws=draws,
        seed=seed,
        delta_pp=round(delta(values), 4),
        interval_pp=[round(cuts[i], 4) for i in (0, -1)],
        omit_one_pp=omitted,
    )


def risks(rows, side):
    ready = []
    incorrect = {}
    missing = {}
    required_errors = []
    for row in rows:
        item = Item(category=row["category"], text=row["text"])
        try:
            result = review_candidates(item, row[side]["raw"])
        except ValueError:
            continue
        if result["required_missing"] or result["issues"]:
            continue
        key = row["id"]
        ready.append(key)
        errors = sorted(
            k for k, v in result["evidence"].items() if row["gold"].get(k) != v["quote"]
        )
        if errors:
            incorrect[key] = errors
            if set(errors) & set(REQUIRED[item.category]):
                required_errors.append(key)
        absent = sorted(row["gold"].keys() - result["evidence"].keys())
        if absent:
            missing[key] = absent
    return dict(
        ready=sorted(ready),
        incorrect=incorrect,
        missing=missing,
        required_errors=sorted(required_errors),
    )


def audit(folder, draws=10000):
    result = {}
    for split, group in report(folder)["groups"].items():
        rows = group["samples"]
        result[split] = dict(
            sensitivity=sensitivity(clusters(split, rows), draws),
            before=risks(rows, "before"),
            after=risks(rows, "after"),
        )
    return result


if __name__ == "__main__":
    print(json.dumps(audit(Path("docs/results")), ensure_ascii=False, indent=2))
