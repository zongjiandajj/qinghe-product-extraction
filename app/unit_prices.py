"""Controlled unit-price counterfactuals and offline regrading."""

import json
from pathlib import Path

from app.price_terms import replay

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


def report(folder):
    return replay(folder, cases(), MODES, verify_source=True)
