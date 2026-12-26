"""Synthetic suppliers. Reserve entire product families and prose patterns for evaluation."""

from pathlib import Path
import json
import random
from app.domain import EXTRA, Item, clean, inspect

ROOT = Path("data")
GROUPS = [
    (
        "保温杯 随行杯 运动水壶 咖啡杯 冷水壶 茶杯 旅行壶 吸管杯 直饮杯 焖茶壶 玻璃杯 儿童水壶",
        "不锈钢 Tritan 玻璃",
        "350mL 0.45L 500毫升 1升",
        "6小时 8小时 12小时",
    ),
    (
        "衬衫 短袖 卫衣 长裤 外套 连衣裙 风衣 西装 针织衫 背心 半裙 夹克",
        "棉 亚麻 羊毛",
        "S M L XL",
        "修身 宽松 直筒",
    ),
    (
        "充电头 充电宝 台灯 扩展坞 蓝牙音箱 氛围灯 风扇 车充 插线板 麦克风 充电器 桌面音响",
        "铝合金 ABS 硅胶",
        "20W 65瓦 0.1kW 30W",
        "USB-C USB-A Type-C",
    ),
]


def generate():
    rng = random.Random(773)
    result = {"train": [], "validation": [], "test": []}
    for i, (cat, (names, mats, main, other)) in enumerate(zip(EXTRA, GROUPS)):
        for j, name in enumerate(names.split()):
            split = "train" if j < 8 else "validation" if j < 10 else "test"
            for n in range(8 if j < 8 else 2):
                a, b = EXTRA[cat]
                brand = (
                    rng.choice("云禾 南桥 山芽 浅木".split())
                    if j < 8
                    else ("南丘" if j < 10 else "晴岸")
                )
                info = {
                    "商品名称": f"{rng.choice('晨暮松海')}系列{name}",
                    "品牌": brand,
                    "品类": name,
                    "规格": rng.choice(["单件", "两件套"]),
                    "型号": f"Q{i}{j:02}-{n}",
                    "材质": rng.choice(mats.split()),
                    "颜色": rng.choice("雾蓝 暖白 浅灰 墨绿".split()),
                    "尺寸": rng.choice(["18cm", "26cm"]),
                    "价格": f"{rng.randrange(3, 45) * 10 - 1}.90元",
                    "商品卖点": rng.choice(["轻巧便携", "简约设计", "易清洁"]),
                    "包装": rng.choice(["纸盒", "礼盒"]),
                    a: rng.choice(main.split()),
                    b: rng.choice(other.split()),
                }
                for key in list(info):
                    if (
                        key not in ("商品名称", "品类", a, "价格")
                        and rng.random() < 0.46
                    ):
                        del info[key]
                if n in (1, 4):
                    del info[rng.choice(["价格", a])]
                parts = list(info.items())
                rng.shuffle(parts)
                if (j < 8 and n % 3 == 2) or (j >= 8 and n == 1):
                    d = dict(info)
                    title = d.pop("商品名称")
                    kind = d.pop("品类")
                    lead = (
                        f"这款{title}属于{kind}，"
                        if j < 8
                        else (
                            f"上新{title}，归到{kind}。"
                            if j < 10
                            else f"请录入「{title}」（{kind}）。"
                        )
                    )
                    text = (
                        lead
                        + "，".join(k + "为" + v for k, v in d.items())
                        + "。不含赠品。"
                    )
                else:
                    text = rng.choice(["；", " | ", "\n"]).join(
                        k + "：" + v for k, v in parts
                    )
                    if n in (0, 3):
                        text += "；原价：599元"
                result[split].append(
                    dict(id=f"{split}-{i}-{j}-{n}", category=cat, text=text, gold=info)
                )
    for rows in result.values():
        rng.shuffle(rows)
    return result


def verify(groups):
    families = set()
    seen = set()
    for split, rows in groups.items():
        current = set()
        for row in rows:
            item = Item(category=row["category"], text=row["text"])
            gold = row["gold"]
            assert clean(item.text) not in seen
            seen.add(clean(item.text))
            current.add(gold["品类"])
            report = inspect(item, json.dumps(gold))
            assert not report["issues"], (row, report)
        assert not families & current
        families.update(current)


def read(split):
    return [json.loads(s) for s in (ROOT / f"{split}.jsonl").read_text().splitlines()]


if __name__ == "__main__":
    groups = generate()
    verify(groups)
    for split, rows in groups.items():
        (ROOT / f"{split}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        )
        print(split, len(rows))
