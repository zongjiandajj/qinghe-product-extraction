# 同品改写实验

一家供应商给“海栈手冲壶”填标准字段，另一家写“品名、类别、售价”，第三家把参数放进一段介绍。抽取器能否保持相同的六个键值？

[36 条输入和金标](../data/forms.jsonl) · [标签规则](results/forms-rules.json) · [基座](results/forms-base.json) · [LoRA](results/forms-adapter.json)

## 实验设置

- 固定原来按验证损失选出的第 96 步 LoRA。训练结束后构造 12 件虚构商品，每个上架类目 4 件，具体品类与训练、验证、模板留出集不重合。每件商品有标准标签、别名标签和手写文案三种写法。保留相同的 6 个键值，别名版只改商品名称、品类、价格三个标签。手写文案同时改变了句式和顺序，无法单独归因。
- 在同一台 M1 Pro 上离线串行运行三个引擎。模型使用 MPS，规则使用 CPU。每条单独推理，用原始响应严格计分，不做别名转换、校验过滤或人工更正。规则自身能识别标签别名。两类标签输入占三分之二，混合得分受这个比例影响。
- 每种写法共 72 个标注字段。整体 Micro-F1 为全部命中数的两倍除以预测数与 216 之和，非三列简单平均。不可解析或非对象的输出视为零预测。稳定命中按每件商品三次均正确的字段交集统计，分母为 72。整件全对要求三次均无漏填、错值和多填。
- 这是 12 组相关样本，不能按 36 件独立商品推断泛化能力。金标未经外部盲审，未用于选检查点。原模板集与压力集的结果保持单列。

## 结果

| 引擎 | 整体 Micro-F1 | 标准标签 | 别名标签 | 手写文案 | 稳定命中 | 整件全对 |
|---|---:|---:|---:|---:|---:|---:|
| 标签规则 | 80.00% | 100% | 100% | 0% | 0/72 | 0/12 |
| Qwen2.5 基座 | 42.25% | 44.12% | 56.87% | 20.00% | 5/72 | 0/12 |
| 同一基座 + LoRA | 75.12% | 99.30% | 82.52% | 38.71% | 13/72 | 0/12 |

LoRA 命中 154 个字段，预测 194 个，金标 216 个。Precision 为 79.38%，Recall 为 71.30%。相对基座，按未舍入的计数算，整体 F1 提升 32.87 个百分点。规则在两种带标签文本上全对，遇到手写文案没有预测。LoRA 在手写文案上命中更多，但整体仍低于规则。没有任何引擎在一组的三种写法上都完全正确。

在工作台打开「模型对比 → 同品改写」，切换商品与引擎，按“标注 → 预测”核对差异。展开原始输出可以检查 JSON 解析失败。GET /api/forms 返回同一份回放，无需权重。

![同一商品的三种写法](screens/forms.png)

## 复现

在[本地权重与环境](training.md)就绪后，从仓库根目录执行。输出写入独立目录。

```sh
export HF_HUB_OFFLINE=1
for kind in rules base adapter; do
  python -m scripts.evaluate --kind "$kind" --device mps --split forms \
    --base models/base --adapter runs/mps/best --out "runs/check/forms-$kind.json"
done
python - <<'PY'
from pathlib import Path
from app.forms import report
for name, entry in report(Path("runs/check")).items():
    print(name, entry["total"], entry["stable"], entry["exact"])
PY
```

只有 adapter 加载适配器。运行 `python -m pytest tests/test_forms.py` 会重算仓库归档，核对三路输入和标注，离线验证各组分数。

[手机端核对样例](screens/forms-mobile.png)
