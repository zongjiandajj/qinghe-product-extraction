"""Training-only target ordering. Never use the labels as model input."""

import re


def by_mention(row):
    if not row["id"].startswith("train-"):
        raise ValueError("只允许调整训练集的字段顺序")
    gold = row["gold"]
    positions = {}
    occupied = set()
    # Match long values first, so the category inside a title cannot consume it.
    for key, value in sorted(gold.items(), key=lambda pair: -len(pair[1])):
        for match in re.finditer(re.escape(value), row["text"]):
            span = range(*match.span())
            if not occupied.isdisjoint(span):
                continue
            positions[key] = match.start()
            occupied.update(span)
            break
        else:
            raise ValueError(f"{row['id']} 找不到独立的字段片段 {key}")
    ordered = {key: gold[key] for key in sorted(positions, key=positions.get)}
    return dict(row, gold=ordered)
