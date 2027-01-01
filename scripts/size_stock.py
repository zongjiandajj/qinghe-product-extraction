"""Replay fixed garment listings with or without sellable size evidence."""

import argparse
import json
from pathlib import Path

from app.distractions import fingerprint
from app.domain import Item, review_candidates
from app.inference import Hybrid, engine
from app.spec_pairs import ARMS
from scripts.evaluate import predict_rows

ROOT = Path(__file__).resolve().parents[1]
MODES = ("single", "positive", "blocked", "unknown")
PRODUCTS = (
    ("夏汐衬衫", "衬衫", "S", "暂未提供", "已售罄"),
    ("苔原风衣", "风衣", "L", "待补充", "缺货"),
    ("小屿卫衣", "卫衣", "XL", "待确认", "库存为0件"),
    ("叶影长裙", "长裙", "M", "暂无", "已下架"),
    ("溪谷短裤", "短裤", "XXL", "不详", "库存：0"),
    ("浮白斗篷", "斗篷", "均码", "未填写", "暂时无货"),
    ("海盐长裤", "长裤", "32", "待定", "断货"),
    ("迎风马甲", "马甲", "3XL", "请咨询客服", "已售完"),
    ("晴岚外套", "外套", "XS", "未知", "无库存"),
    ("月渡夹克", "夹克", "XL", "未标注", "库存0件"),
    ("桥下棉服", "棉服", "165/88A", "待更新", "无货"),
    ("朝雾背心", "背心", "M", "未提供", "库存为零"),
)


def cases():
    rows = []
    for i, (name, category, size, unknown, blocked) in enumerate(PRODUCTS, 1):
        base = f"商品名称：{name}；品类：{category}；价格：{69 + i * 5}元；尺码："
        tails = (size, size + "；库存：10件", size + "；" + blocked, unknown)
        for mode, tail in zip(MODES, tails, strict=True):
            rows.append(dict(id=f"G{i:02}-{mode}", category="服饰", text=base + tail))
    return rows


def score(predictions):
    details = {}
    for row, expected in zip(predictions, cases(), strict=True):
        if any(row[k] != v for k, v in expected.items()):
            raise ValueError("尺码输入不一致")
        try:
            r = review_candidates(Item(category="服饰", text=row["text"]), row["raw"])
        except ValueError:
            result = dict(size=None, ready=False, invalid=True)
        else:
            result = dict(
                size=r["values"].get("尺码"),
                ready=not r["required_missing"] and not r["issues"],
                invalid=False,
            )
        details[row["id"]] = result
    return details


def generate(name, folder):
    adapter = ARMS[name]
    device = "mps" if adapter else "cpu"
    model = engine("adapter" if adapter else "rules", "models/base", device, adapter)
    predictions = predict_rows(cases(), model)
    batch = dict(
        model=name,
        adapter=adapter,
        device=device,
        inputs_sha256=fingerprint(cases()),
        predictions=predictions,
    )
    batch["original"] = score(predictions)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"{name}.json").open("x") as file:
        json.dump(batch, file, ensure_ascii=False, indent=2)
        file.write("\n")


def summarize(details):
    expected = {row["id"] for row in cases()}
    if set(details) != expected:
        raise ValueError("尺码判定不完整")
    counts = {}
    for mode in MODES:
        accepted = []
        for i, (_, _, size, _, _) in enumerate(PRODUCTS, 1):
            key = f"G{i:02}-{mode}"
            result = details[key]
            if not isinstance(result["ready"], bool) or not isinstance(result["invalid"], bool):
                raise ValueError("判定状态异常")
            if result["ready"]:
                if result["invalid"] or not result["size"]:
                    raise ValueError("送审记录缺少有效尺码")
                if mode in ("single", "positive") and result["size"] != size:
                    raise ValueError("送审记录尺码不正确")
                accepted.append(key)
        counts[mode] = len(accepted)
    counts["invalid"] = sum(r["invalid"] for r in details.values())
    return counts


def replay(folder, name):
    batch = json.loads((folder / f"{name}.json").read_text())
    if (
        batch["inputs_sha256"] != fingerprint(cases())
        or batch["model"] != name
        or batch["adapter"] != ARMS[name]
        or batch["device"] != ("cpu" if name == "rules" else "mps")
    ):
        raise ValueError("输入或方案不同")
    current = score(batch["predictions"])
    # Only substitute locally produced rule outputs on actual rule routes.
    # Keep the frozen model output on every adapter route.
    routed = []
    rule_ids = []
    for row in batch["predictions"]:
        item = Item(category=row["category"], text=row["text"])
        route, predict = Hybrid(None).select(item)
        if route == "rules":
            rule_ids.append(row["id"])
            row = dict(row, raw=predict(item))
        routed.append(row)
    original = batch["original"]
    return dict(
        archived=summarize(original),
        current=summarize(current),
        hybrid=summarize(score(routed)),
        rule_routes=len(rule_ids),
        changed=[k for k, v in current.items() if original[k] != v],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--generate", choices=ARMS)
    parser.add_argument("--folder", type=Path)
    args = parser.parse_args()
    if args.generate:
        if not args.folder:
            parser.error("请指定另存目录 --folder")
        generate(args.generate, args.folder)
    else:
        for name in ARMS:
            print(name, replay(args.folder or ROOT / "docs/results/size-stock", name))
