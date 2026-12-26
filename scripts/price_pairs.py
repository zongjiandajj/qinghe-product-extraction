"""Replay paired supplier edits against frozen, local model predictions."""

import argparse
import json
from pathlib import Path

from app.domain import Item, clean, inspect
from app.inference import engine
from scripts.dataset import read
from scripts.evaluate import predict_rows


def expand(pairs):
    seen = {
        clean(row["text"])
        for split in ("train", "validation", "test", "challenge")
        for row in read(split)
    }
    ids = set()
    rows = []
    for pair in pairs:
        key = pair["id"]
        if key in ids or "价格" in pair["gold"] or not pair["a"][1] or pair["a"][1] == pair["b"][1]:
            raise ValueError(f"{key} 必须有唯一编号和不同的价格标注")
        ids.add(key)
        for side in ("a", "b"):
            suffix, price = pair[side]
            item = Item(category=pair["category"], text=pair["prefix"] + suffix)
            text = clean(item.text)
            gold = dict(pair["gold"])
            if price is not None:
                gold["价格"] = price
            quotes = inspect(item, json.dumps(gold))["evidence"]
            if (
                text in seen
                or set(quotes) != set(gold)
                or any(v not in clean(pair["prefix"]) for v in pair["gold"].values())
            ):
                raise ValueError(f"{key} 输入重复或标注缺少原文证据")
            seen.add(text)
            rows.append(dict(id=key + side, category=item.category, text=item.text, gold=gold))
    return rows


def generate(args):
    rows = expand(read("price_pairs"))
    model = engine(args.kind, str(args.base), args.device, str(args.adapter))
    predict_rows(rows, model)
    report = dict(kind=args.kind, device="cpu" if args.kind == "rules" else args.device, rows=rows)
    args.out.mkdir(exist_ok=True, parents=True)
    (args.out / f"pairs-{args.kind}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", choices=("rules", "base", "adapter"), required=True)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--base", default="models/base", type=Path)
    parser.add_argument("--adapter", default="runs/mps/best", type=Path)
    parser.add_argument("--out", default=Path("runs/prices"), type=Path)
    generate(parser.parse_args())
