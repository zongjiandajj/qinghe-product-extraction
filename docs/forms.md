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
for kind in rules base adapter hybrid; do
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

adapter 和 hybrid 加载适配器。运行 `python -m pytest tests/test_forms.py` 会重算仓库归档，核对三路输入和标注，离线验证各组分数。

[手机端核对样例](screens/forms-mobile.png)

## 根据输入决定是否调用模型

上述三组推理结果暴露了两种互补的错误。规则认得“售价”，但很难处理“能装650mL”。LoRA 能从完整句子中摘录部分字段，却可能直接输出非标准键“售价”。因此增加了可选的 [Hybrid 分流](../app/inference.py)。下表是看过原实验后对同一批样本的复测，包含校验规则的贡献，不能当作新的模型分数或独立盲测。

| 虚构资料 | 走规则 / 调用 LoRA | 命中 / 预测 / 标注 | 纯 LoRA F1 | 分流后 F1 |
|---|---:|---:|---:|---:|
| [同品改写](results/forms-hybrid.json) | 24 / 12 | 168 / 196 / 216 | 75.12% | 81.55% |
| [模板留出](results/test-hybrid.json) | 0 / 12 | 94 / 95 / 101 | 95.92% | 95.92% |
| [手写压力](results/challenge-hybrid.json) | 1 / 8 | 23 / 37 / 47 | 50.00% | 54.76% |

同品改写的两类标签样本全部走规则。三种写法均命中的字段从 13/72 增至 24/72，整件全对仍为 0/12。手写文案仍走模型，原始 F1 仍是 38.71%。从 36 次模型调用降到 12 次取决于这批输入的格式分布。模板留出集包含原价等额外信息或自然语言，全部交给模型。压力集只分流了 C05。

![在同品改写中查看每条路径](screens/forms-hybrid.png)

- 程序先检查每段是否能按标签拆分、字段是否唯一、在类目内，且必填项、价格和原文校验均通过。使用换行、分号、句号或竖线分段，含多余冒号或逗号等混合内容会交给模型。程序无法识别所有混入字段值的语句，仍需人工核对。
- 路由只看当前原文和类目，不读取金标、样本编号、文件名或其他引擎的成绩。两条路径都经过候选校验和人工批准。模型失败会保留错误供复核。后台服务仍在启动时加载权重，节省的是部分生成调用。
- 本地启动与复现如下。工作台顶部显示分流模式，单品原文下方及处理记录显示实际执行路径。[查看真实模型联调截图](screens/hybrid-live.png)

```sh
export HF_HUB_OFFLINE=1
for split in forms test challenge; do
  python -m scripts.evaluate --kind hybrid --split "$split" --base models/base \
    --adapter runs/mps/best --device mps --out "runs/check/$split-hybrid.json"
done
python -m scripts.adapter_walk --mode hybrid
ENGINE=hybrid DEVICE=mps BASE_MODEL=models/base ADAPTER=runs/mps/best ./scripts/start.sh
```
