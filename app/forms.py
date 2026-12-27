"""Compare frozen predictions for three phrasings of the same product."""

import json

from app.diagnostics import replay

FORMS = ("standard", "alias", "copy")


def compare(rows):
    indexed = {r["id"]: r for r in rows}
    ids = sorted({key.partition("-")[0] for key in indexed})
    expected = {f"{key}-{form}" for key in ids for form in FORMS}
    if not rows or len(indexed) != len(rows) or set(indexed) != expected:
        raise ValueError("每件商品必须有三种不重复的写法")
    raw = replay(rows, "raw")
    samples = {r["id"]: r for r in raw["samples"]}
    products = []
    for key in ids:
        versions = {form: indexed[f"{key}-{form}"] for form in FORMS}
        ref = versions["standard"]
        if len({r["text"] for r in versions.values()}) != 3 or any(
            not r["gold"] or r["gold"] != ref["gold"] or r["category"] != ref["category"]
            for r in versions.values()
        ):
            raise ValueError("同一商品的三种写法必须内容不同且标注一致")
        cases = {}
        stable = set(ref["gold"])
        for form, row in versions.items():
            sample = samples[row["id"]]
            correct = {d["field"] for d in sample["details"] if d["result"] == "correct"}
            stable &= correct
            cases[form] = dict(
                **row,
                **{k: sample[k] for k in ("issues", "details")},
                exact=len(correct) == len(sample["details"]),
            )
        products.append(
            dict(
                id=key,
                cases=cases,
                stable=sorted(stable),
                exact=all(c["exact"] for c in cases.values()),
            )
        )
    by_form = {form: replay([p["cases"][form] for p in products], "raw")["total"] for form in FORMS}
    return dict(
        total=raw["total"],
        by_form=by_form,
        products=products,
        exact=sum(p["exact"] for p in products),
        stable=sum(len(p["stable"]) for p in products),
        fields=by_form["standard"]["gold"],
    )


def report(root):
    results = {}
    reference = None
    for name in ("rules", "base", "adapter", "hybrid"):
        saved = json.loads((root / f"forms-{name}.json").read_text())
        snapshot = {r["id"]: (r["text"], r["gold"], r["category"]) for r in saved["rows"]}
        if reference is not None and reference != snapshot:
            raise ValueError("各引擎必须使用相同样本")
        reference = snapshot
        results[name] = compare(saved["rows"])
    return results
