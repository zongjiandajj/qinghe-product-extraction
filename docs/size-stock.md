# 写了尺码就能上架吗？

“尺码：M；库存：0件”和“尺码：M；库存：10件”都能原样摘出 M。前者应先确认库存，后者的数字不能变成第二个尺码。只写“尺码：待补充”也不能拿占位文字送审。

## 固定输出回放

[实验脚本](../scripts/size_stock.py)新编 12 件服装，每件保留品名、品类、售价，只替换结尾。每组 12 条。标签规则在 CPU 运行，两组既有 LoRA 在本机 Apple MPS 离线生成，未训练模型。用同一份输出对比[修改前的复核](https://github.com/zongjiandajj/qinghe-product-extraction/tree/4a5a4f639c82963f9ab501713dccdb66765c69a1)和当前复核。

| 原始输出 | 仅尺码可送审 | 另附库存 10 件可送审 | 缺货误送审 | 占位误送审 | 输出无法复核 / 48 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [标签规则](results/size-stock/rules.json) | 12 → 12 | 12 → 12 | 12 → 0 | 6 → 0 | 0 |
| [改写组](results/size-stock/varied.json) | 12 → 12 | 12 → 12 | 12 → 0 | 6 → 0 | 0 |
| [原文顺序组](results/size-stock/mention.json) | 12 → 12 | 0 → 0 | 6 → 0 | 6 → 0 | 17 |

送审条件为复核通过且必填齐全，仍需人工批准。最后一列为复核函数抛出格式或契约错误的条数，按不能送审计，不能把这些拒绝全部归功于库存识别。例如 G01-positive 的原文顺序组额外生成了不在契约里的“库存”键，整条无法复核。当前复核只处理明确关联的相邻库存说明和常见占位词，无法查实时库存或跨仓调拨。实验为定向合成回归，参与了规则设计。

## 复现

在仓库根目录用 `python -m scripts.size_stock` 离线重算。逐条核对输入指纹、顺序、方案和基本判定约束，输出两版汇总与变化编号。历史判定保存在 `original` 中，当前复核读取归档的 `raw`，无需权重。

已备好本地模型时，可用 `python -m scripts.size_stock --generate mention --folder /tmp/size-check` 生成新记录。另两组分别用 `varied`、`rules`，然后运行 `python -m scripts.size_stock --folder /tmp/size-check`。新记录以生成时的复核代码为基准，不覆盖同名文件。
