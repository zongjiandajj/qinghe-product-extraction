# 把功率填进包装栏，复核能发现吗？

在「模型对比 → 包装与包邮」打开 P11，展开「只加包装」。[固定顺序模型](results/packing/varied.json)同时把 12W 写入功率和包装。原文确实有这个值，但商品实际用的是吸塑盒。切到原文顺序模型，可以看到包装正确时，商品名和品牌仍可能有差异。

[桌面截图](screens/packing.png) · [窄屏截图](screens/packing-mobile.png) · [原始样本](../data/packing.jsonl) · [复算与分流](../app/packing.py)

## 只改两项信息

杯壶、服饰、数码各 4 件，每类各 2 件标签、2 件自然句。每件基于同一份资料构造四条输入，分别保留原文、只加配送、只加真实包装、同时加入两项。组合样本交替安排两项的出现顺序。固定 48 条合成输入后，在本机分别运行规则和两组已有的 LoRA，共 144 份输出。推理只接收编号、类目、正文，标注来自样本生成器。没有重训或联网调用模型。

## 实测与回放

| 方案 | 原始整条正确 / 48 | 复核后正确且可送审 / 48 | 其中标签 / 24 | 其中自然句 / 24 | 可送审但字段有差异 | 四条全对且可送审 / 12 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [规则](results/packing/rules.json) | 24 | 24 | 24 | 0 | 0 | 6 |
| [固定顺序](results/packing/varied.json) | 35 | 35 | 19 | 16 | 0 | 4 |
| 固定顺序 + 分流 | 40 | 40 | 24 | 16 | 0 | 7 |
| [原文顺序](results/packing/mention.json) | 19 | 19 | 19 | 0 | 4 | 2 |
| 原文顺序 + 分流 | 24 | 24 | 24 | 0 | 4 | 6 |

- 原始整条正确要求可解析、符合类目约束，字段和值全部与标注一致，不比较 JSON 键序。复核后用证据原文逐字段核对，漏填可选包装也计错。无效输出不能算正确留空。
- 可送审要求无问题且必填项齐全，仍需人工确认。分流采用当前代码选择的 24 条标签规则和另 24 条原始模型输出，未重复推理。分流行的原始列按选路后的候选计算。
- 用同一批输出对照[调整前的复核](https://github.com/zongjiandajj/qinghe-product-extraction/commit/220a4987e1f3e5c29624603a6a3154aeb59a9f77)。固定顺序出现 1 条可送审的包装错误（P11 的 12W），原文顺序出现 2 条（P02 的首单、P09 的新客）。现在这 3 条都要求处理，未自动补填。原文顺序在 P11 的四条输出都把“澜尾小音箱”拆成品牌和名称，资料没有独立品牌标注，仍需人工判断。
- 这些结果用于开发和回归。标签与自然句使用不同商品，不能据此拆分文体和商品差异的影响。组内四次改写相关，不能外推至真实商家或线上准确率。

## 复现

安装项目测试依赖后，在仓库根目录运行以下命令。复算无需模型，页面的下载按钮也提供逐条结果。

```bash
python -m pytest -q tests/test_packing.py
python -c 'from pathlib import Path; from app.packing import report; print({k:v["summary"] for k,v in report(Path("docs/results/packing"))["arms"].items()})'
```

重新推理需准备本地基座和[两套适配器](../app/spec_pairs.py)，LoRA 使用 MPS。写入新目录以保留归档，脚本拒绝覆盖已有文件。

```bash
out=$(mktemp -d)
for arm in rules varied mention; do
  HF_HUB_OFFLINE=1 python -m scripts.packing "$arm" --out "$out"
done
```
