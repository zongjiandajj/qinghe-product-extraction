"""Frozen paired evaluation. Never train on these inputs or pass gold to inference."""

from app.domain import Item
from scripts.dataset import read


def expand():
    rows = []
    for case in read("distractions"):
        for side in ("a", "b"):
            text = case["text"] + ("；" + case["extra"] if side == "b" else "")
            item = Item(category=case["category"], text=text)
            rows.append(dict(id=case["id"] + side, **item.model_dump(), gold=case["gold"]))
    return rows
