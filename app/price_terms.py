"""Evaluate a single-unit public listing price under explicit promotion conditions."""

import json
from pathlib import Path

from app.distractions import fingerprint
from app.domain import Item, review_candidates
from app.spec_pairs import assess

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
    return score_cases(batch, cases(), MODES)


def score_cases(batch, rows, modes, *, explain=False):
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
            if explain:
                scores["issues"] = checked["issues"]
                scores["missing"] = checked["required_missing"]
        except ValueError:
            ready = False
            if explain:
                scores.update(issues=["输出结构无效，需人工核实"], missing=[])
        details[key] = dict(**scores, ready=ready)
    return dict(summary=aggregate(details, modes), details=details)


def aggregate(details, modes=MODES):
    groups = sorted({k.split("-")[0] for k in details})
    summary = {}
    for stage in ("raw", "review"):
        summary[stage] = dict(
            complete=sum(
                all(details[f"{g}-{mode}"][stage] == "correct" for mode in modes) for g in groups
            ),
            invalid=sum(v[stage] == "invalid" for v in details.values()),
            **{
                mode: sum(details[f"{g}-{mode}"][stage] == "correct" for g in groups)
                for mode in modes
            },
        )
    summary["ready"] = {
        mode: sum(details[f"{g}-{mode}"]["ready"] for g in groups) for mode in modes
    }
    summary["unsafe"] = [k for k, v in details.items() if v["ready"] and v["review"] != "correct"]
    return summary


def report(folder):
    """Re-grade frozen outputs and simulate routing without loading a model."""
    return replay(folder, cases(), MODES)


def replay(folder, rows, modes, *, verify_source=False):
    from app.domain import rules
    from app.inference import Hybrid
    from app.spec_pairs import ARMS

    routes = {}
    overrides = {}
    for row in rows:
        item = Item(category=row["category"], text=row["text"])
        route, reason = Hybrid.decision(item)
        routes[row["id"]] = {"route": route, "reason": reason}
        if route == "rules":
            overrides[row["id"]] = rules(item)

    arms = {}
    for name, adapter in ARMS.items():
        try:
            batch = json.loads((folder / f"{name}.json").read_text())
            if (batch["model"], batch["adapter"], batch["device"]) != (
                name,
                adapter,
                "mps" if adapter else "cpu",
            ):
                raise ValueError("归档模型不匹配")
            old = batch["details"]
            output = {p["id"]: p["raw"] for p in batch["predictions"]}
            if not all(isinstance(v, str) for v in output.values()):
                raise ValueError("原始输出不完整")
            if verify_source:
                inputs = {r["id"]: (r["category"], r["text"]) for r in rows}
                if any(
                    inputs.get(p["id"]) != (p["category"], p["text"]) for p in batch["predictions"]
                ):
                    raise ValueError("归档商品资料与预测编号不匹配")
            current = score_cases(batch, rows, modes, explain=True)
            if (
                old.keys() != current["details"].keys()
                or any(
                    old[key]["raw"] != current["details"][key]["raw"]
                    or type(old[key]["ready"]) is not bool
                    or old[key]["review"]
                    not in {"correct", "invalid", "miss", "false_fill", "wrong"}
                    for key in old
                )
                or aggregate(old, modes) != batch["summary"]
            ):
                raise ValueError("归档判分不一致")
            arm = {
                "output": output,
                "archive": {"summary": batch["summary"], "details": old},
                "current": current,
            }
            if adapter:
                simulated = output | overrides
                arm["hybrid"] = score_cases(
                    {
                        "predictions": [{"id": k, "raw": v} for k, v in simulated.items()],
                        "inputs_sha256": batch["inputs_sha256"],
                    },
                    rows,
                    modes,
                    explain=True,
                )
            arms[name] = arm
        except (OSError, KeyError, AttributeError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("报价归档缺失或不完整") from exc
    return {"rows": rows, "arms": arms, "routes": routes, "overrides": overrides}
