# 换一种训练措辞，抽取能力会变吗

同一个 Qwen2.5-0.5B-Instruct 基座，两次从头训练 LoRA。在新的 30 条虚构商品资料上，按原文严格比较字段名与字段值，原措辞组 Micro-F1 为 **59.51%**，改写组为 **80.48%**。按每条资料分别算 F1，有 23 条提高、5 条持平、2 条下降。下降和未能解析的结果全部保留。

[测试前冻结的设计、配置与数据版本](https://github.com/zongjiandajj/qinghe-product-extraction/commit/0b319e1) · [训练步骤](training.md#输入措辞对照实验) · [逐条金标](../data/unseen.jsonl) · [重算脚本](../app/wording.py)

![本机对照训练的结果和两组原始错误](screens/wording.png)

## 斜杠分隔的供货清单

同一份测试资料还用于修复标签解析。以 U23 为例，旧版本将「名称」后的整行视为商品名。现在斜杠后紧接中文标签和冒号时，规则抽取、字段定位、别名复核和可选的模型分流采用同一分隔方式。尺码 165/88A、型号 A/B、并列价格 99元 / 119元 保持原样。出现多个价格仍需核对。

「措辞实验」保留初版归档，并在读取时用当前规则重新抽取。仅 U02、U14、U23 发生变化。30 条样本的原始命中数从 67 增至 85，预测数从 70 增至 86，目标字段 174 个，Micro-F1 从 54.92% 变为 65.38%。三个样本都参与修复，不能将这组回归结果计入微调提升。原始归档保留当时的业务校验结果，复核新任务使用现行规则。

## 哪些条件保持一致

两组均保留同一批 192 条训练目标、顺序、提示、随机种子和模型配置，均在 M1 Pro 上训练 192 步。改写组替换其中 144 条的输入文本，分别改成别名标签与短句。每 32 步使用原有 12 条验证集计算损失。两组各自按最低验证损失选检查点，实际用于推理的步数有所不同。输入长度也有变化，结果不能归为单一词语的因果效果。

| 训练记录 | 最优步 | 最低验证 loss | 可训练参数 |
|---|---:|---:|---:|
| [原措辞组](results/wording/original/history.jsonl) | 96 | 0.10629 | 1,081,344 |
| [改写组](results/wording/varied/history.jsonl) | 192 | 0.06712 | 1,081,344 |

## 业务校验前的逐字段实测

| 方案及原始响应 | 命中 / 预测 / 标注 | 精确率 | 召回率 | Micro-F1 | 合法 JSON | 合规且未填价 |
|---|---:|---:|---:|---:|---:|---:|
| [标签规则](results/wording-rules.json) | 67 / 70 / 174 | 95.71% | 38.51% | 54.92% | 30/30 | 5/6 |
| [基座](results/wording-base.json) | 70 / 207 / 174 | 33.82% | 40.23% | 36.75% | 16/30 | 0/6 |
| [原有 96 步 LoRA](results/wording-mps.json) | 97 / 152 / 174 | 63.82% | 55.75% | 59.51% | 27/30 | 1/6 |
| [原措辞组](results/wording-original.json) | 97 / 152 / 174 | 63.82% | 55.75% | 59.51% | 27/30 | 1/6 |
| [改写组](results/wording-varied.json) | 134 / 159 / 174 | 84.28% | 77.01% | 80.48% | 28/30 | 2/6 |

- 原有适配器和原措辞组最佳检查点都来自第 96 步，这次分别加载，两份原始输出逐条一致。
- Micro-F1 = 2 × 命中 / (预测 + 标注)。全组汇总计数后计算。无效 JSON 计零预测且承担全部漏召回。相较原措辞组，改写组总体提高 20.97 个百分点。按别名标签、自然文案、应省略售价分组，分别从 70.83%、47.69%、57.69% 变为 98.61%、59.54%、82.76%。
- 最后一列只看应省略售价的 6 条。要求 JSON 对象符合类目 Schema 且不含价格键，其他字段仍可能错。改写组只有 2 条达到这个条件。不能用这组的总体字段 F1 推断价格安全性。
- 两组都只跑了一个随机种子。同一作者构造测试情境和金标，每个细分类目只有一件样品，未做独立标注。该结果只描述这次离线实验。

## 如果固定训练步数

两组最低验证损失出现在不同的步数。为了检查差距是否只在两种检查点混用时出现，看到初次结果后，另从同一基座按原有两份配置复跑。除按验证损失选优外，额外保存原措辞组第 192 步和改写组第 96 步。以下均为同一组 30 条合成输入、174 个目标字段，差值根据取整前的指标计算。

| 检查点选择 | 原措辞组 | 改写组 | 相差百分点 | 逐条提高 / 持平 / 下降 |
|---|---:|---:|---:|---:|
| 各自按验证损失选优 | 59.51% | 80.48% | +20.97 | 23 / 5 / 2 |
| 都用 96 步 | 59.51% | [76.45%](results/wording-varied-96.json) | +16.94 | 23 / 5 / 2 |
| 都用 192 步 | [56.28%](results/wording-original-192.json) | 80.48% | +24.20 | 23 / 4 / 3 |

在这组数据上，改写组在两个固定步数都领先。原措辞组继续训练到第 192 步后，命中数从 97 增至 103，但总预测数从 152 增至 192，精确率下降。训练更久不保证抽取得更好。

[原措辞复跑](results/matched/original/history.jsonl)和[改写复跑](results/matched/varied/history.jsonl)的逐步 loss 与首轮在归档精度内一致，最优适配器权重文件本机逐字节比较相同。复跑使用同一随机种子，不能当作独立重复实验，也没有增加测试样本。网页「检查点」可切换这三种比较，导出文件包含实际步数、逐条原始输出和错误。

复跑命令如下，使用新的本地目录，保留第一次训练结果。

```sh
export HF_HUB_OFFLINE=1
for variant in original varied; do
  if [ "$variant" = original ]; then step=192; else step=96; fi
  root="runs/matched/$variant"
  python -m scripts.train --config "configs/$variant.json" --base models/base \
    --output "$root" --save-step "$step"
  python -m scripts.evaluate --kind adapter --base models/base --device mps \
    --adapter "$root/step-$step" --split unseen --out "$root/predictions.json"
done
```

## 从真实输出到复核和导出

本机运行 `HF_HUB_OFFLINE=1 python -m scripts.check_varied --live`，在临时 SQLite 库中通过 FastAPI 测试客户端提交 U01 和 U17。后台线程实际加载本地 MPS 改写组最佳适配器，两条输出与归档逐字一致。复核前导出被拒绝。脚本批准 U01，退回重复尺码的 U17，导出文件只含 U01。操作由脚本模拟，未连接商家。不同设备或软件版本可能产生不同输出，脚本会报告差异。

不带 `--live` 时使用归档响应回放相同的复核流程，适合在无模型环境下验证。需要安装开发测试依赖。

## 旧样本回归

保留初版适配器，另用改写组最优检查点在 MPS 上重跑已有样本。前三行是业务校验前的字段 Micro-F1，最后一行要求同一商品的两份价格都答对，无效输出不能算作正确省略，其他字段另行分析。旧集已用于分析和设计，不能作独立盲测。

| 已知样本 | 初版 LoRA | 改写组 |
|---|---:|---:|
| 模板留出集，12 条 | [95.92%](results/adapter.json) | [92.86%](results/wording/varied/test.json) |
| 手写压力集，9 条 | [50.00%](results/challenge-adapter.json) | [73.79%](results/wording/varied/challenge.json) |
| 同品改写，36 条 | [75.12%](results/forms-adapter.json) | [86.19%](results/wording/varied/forms.json) |
| 售价对照，9 对，原始 / 校验 / 复核候选 | [0 / 1 / 4 对](results/pairs-adapter.json) | [3 / 5 / 5 对](results/wording/varied/pairs-adapter.json) |

模板集退步 3.06 个百分点，且改写组复核候选仍有 4 对未通过。保留原部署配置，遇到缺价或冲突继续走人工核对。

## 面试演示

打开「模型对比 → 措辞实验」，点「下降」。U17 的原文尺码为 165/88A，改写组重复输出两个尺码键，严格解析拒绝整条。U18 把颜色当成品牌，又把尺码当成颜色，原文里确实都有这些字符串。核对原文片段只能检查出处，不能保证字段语义正确。点「应省略售价」查看 U10 中两个冲突的价格键。

接口 GET /api/wording 使用五份归档，先核对样本 ID、类目、原文、分组与金标，再逐条重算和配对。下载的 JSON 保留所有测试商品。切换分组和升降只改变页面筛选范围，统计表始终基于全组。

## 复现实验

完成[两组训练](training.md#输入措辞对照实验)以及初版训练后执行。以下命令输出到本地 runs，仓库归档不变。

```sh
export HF_HUB_OFFLINE=1
for variant in rules base mps original varied; do
  case "$variant" in
    rules|base) kind="$variant"; weights="" ;;
    mps) kind=adapter; weights=runs/mps/best ;;
    *) kind=adapter; weights="runs/wording/$variant/best" ;;
  esac
  python -m scripts.evaluate --kind "$kind" --base models/base --device mps \
    --adapter "$weights" --split unseen --out "runs/check/wording-$variant.json"
done
for split in test challenge forms; do
  python -m scripts.evaluate --kind adapter --base models/base --device mps --adapter runs/wording/varied/best --split "$split" --out "runs/check/varied/$split.json"
done
python -m scripts.price_pairs --kind adapter --device mps --adapter runs/wording/varied/best --out runs/check/varied
python - <<'PY'
from pathlib import Path
from app.wording import report
data = report(Path("runs/check"))
print(data["tables"], data["movements"])
PY
```

仅复核归档可运行 `python -m pytest -q tests/test_wording.py`。本地临时运行改写版可使用 `ENGINE=adapter DEVICE=mps BASE_MODEL=models/base ADAPTER=runs/wording/varied/best ./scripts/start.sh`。默认启动和原有权重保持原样。

## 混合分流实测

在「模型对比 → 措辞实验」选择验证损失最优的检查点，再按「规则直出」筛选 U12。原文写了「版型：束脚」，改写组 LoRA 却用了「尺型」。这条资料的标签齐全，混合方案直接选规则输出，修正了这一个字段。切换到「调用 LoRA」查看 U14，规则可以抽取部分信息，但分段与可识别的标签无法一一对应，仍交给模型。页面和 JSON 用当前分流函数逐条选择现有结果，不会启动模型。

![U12 别名标签案例中的字段差异与分流原因](screens/routing.png)

### 同进程交替运行

在本机 MPS 上同时使用同一份改写组最优权重和现有规则。先对两条路径各预热一次，然后把 30 条虚构资料各测两轮。逐条交替执行 A/B 和 B/A，第二轮交换先后，每份资料在两种顺序下各出现一次。按每次分流及推理的实际耗时计算平均值和最近秩 P95，计时前后等待 MPS 完成。包含构造提示词和解码，排除权重加载、HTTP、数据库、人工复核及统一的后置校验。分流器自身做的前置校验在计时内。

| 方案 | 实际模型生成 / 调用 | 平均耗时 | P95 | 原始字段 Micro-F1 | 现行严格校验后 Micro-F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 改写组 LoRA | 60 / 60 | 1348.115 ms | 1568.788 ms | 80.48% | 78.37% |
| 规则 + 同一 LoRA | 42 / 60 | 916.600 ms | 1543.276 ms | 81.08% | 80.62% |

每轮有 9 条走规则，21 条调用模型。生成调用减少 30%，本次平均耗时降低约 32%，P95 只减少约 26 ms。同机还有其他开发任务运行，只有两轮数据，不能据此推断并发吞吐量或线上时延。

准确性只算 30 条不同输入，共 174 个标注字段。两种方案原始输出都预测 159 个字段，分别命中 134 和 135 个，差别仅来自 U12。严格校验按当前代码对两组重新执行，分别保留 145 个和 151 个字段、命中 125 个和 131 个。仍有两条输出无法解析。资料参与过规则修复，这些结果用于回归对照，不代表独立盲测或额外微调增益。

[120 次记录和输出摘要](results/routing-timing.json) · [复算每次的分流、输出摘要及整体指标](../tests/test_routing.py) · [交替计时脚本](../scripts/benchmark_routing.py)

```bash
python -m pytest -q tests/test_routing.py
# 重新计时需要本地基座、改写组最优权重及 MPS 设备
python -m scripts.benchmark_routing --out runs/check/routing-timing.json
```
