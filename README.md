# 青禾 · 基于大模型微调的商品上架信息抽取平台　v1.0

**供应商同时写了 99 元和 119 元，该用哪个价格上架？** 青禾保留两处原文，阻止这件商品入库。运营可以继续处理同批其他商品，等供应商澄清后再提交新资料。

Python 3.11 · FastAPI · Pydantic · SQLite WAL · 原生 JavaScript · Qwen2.5-0.5B-Instruct · PEFT

[运行与部署](docs/run.md) · [架构与调用链](docs/architecture.md) · [API](docs/api.md) · [微调复现](docs/training.md) · [评测与失败样本](docs/report.md) · [手机界面](docs/screens/mobile.png)

![本地 LoRA 工作台，在原文中定位保温杯的容量和售价，右侧核对标准化值](docs/screens/desk.png)

**[训练措辞对照实验](docs/wording.md)**　两组 LoRA 保持训练目标一致，各训练 192 步。改写 144 条训练输入后，在预先固定的 30 条新虚构商品资料上，按各自最低验证损失选优，原始字段 Micro-F1 从 59.51% 升至 **80.48%**。[固定 96 步对照](docs/wording.md#如果固定训练步数)提高 16.94 个百分点。改写组最佳检查点在旧模板集上从 95.92% 降至 92.86%。打开「模型对比 → 措辞实验 → 下降」可查看失败原文和重复键。演示默认引擎未变。

**[输出字段顺序实验](docs/target-order.md)**　沿用改写组输入，固定第 192 步，按原文顺序生成字段。30 条措辞样本的原始字段 Micro-F1 从 80.48% 升至 **82.28%**，整条命中仍为 14 条。9 条压力样本从 73.79% 降至 52.75%，两条多金额资料出现重复键。工作台保留两组原始输出，未切换默认模型。[逐件剔除与复核回放](docs/target-order.md#去掉一件商品后结论会变吗)显示，仅去掉 U17，措辞组差值就从 +1.80 变为 −0.08 个百分点。

在[同一进程交替实测](docs/wording.md#混合分流实测)中，30 条虚构商品有 9 条由规则直接抽取，其余调用改写组 LoRA。两轮共减少 18 次模型调用。平均耗时从 1348 ms 降至 917 ms，P95 从 1569 ms 变为 1543 ms。可按分流结果筛选，查看 U12 的「版型」为何被模型错写为「尺型」。

**[规格缺失实验](docs/spec-pairs.md)**　电池写着 18 瓦时，能填 18 瓦吗？12 组合成商品逐对检查“缺失时留空、补充后摘对”。本机原文顺序 LoRA 的原始输出通过 6 组，复核候选通过 8 组，仍有 7 条输出违反字段契约。

[包装与包邮](docs/packing.md) · 12 件合成商品各改写 4 次。固定顺序 LoRA 有 35/48 条整条正确且可送审，混合分流回放达到 40/48。展开 P11 查看为什么“12W”不能填成包装，以及另一组模型仍会拆错商品名的情况。[查看演示](docs/screens/packing.png)

[条件写在下一句时](docs/price-scope.md) · “此价仅限会员”和“会员免邮”只差一句话。用 12 件新编商品的 108 份输出逐条回放，三组方案对受限价的误放行均从 12/12 降至 0/12。模型仍可能遗漏功率或多写字段。[定位金额与后文](docs/screens/price-scope.png)

[普通售价与条件价](docs/price-terms.md) · “满 2 件现价 85 元”可以直接上架吗？15 件新编商品、每件 4 种报价。两组 LoRA 各有 7 条仅含条件价的资料曾通过复核。针对这些写法调整后，同一份输出重放均为 0 条误放行。两组模型的并列报价经当前复核分别只有 1/15、0/15 可送审。采用混合分流，15 条并列输入均由规则选出正确普通价并达到送审条件。[逐条比较三个阶段](docs/screens/price-terms.png) · [手机效果](docs/screens/price-terms-mobile.png)

[两笔报价顺序实验](docs/quote-order.md)把售价和原价、运费或作废金额前后交换，再改成两个有效报价。两组 LoRA 的原始输出分别只有 3/12 和 1/12 组在两种顺序都能抽对售价。可逐条检查 108 份原始输出。[工作台对照](docs/screens/quote-order.png)同时展示现行规则。针对作废报价纠错后，同批开发样本中符合入库条件的有效报价从 18/24 增至 24/24，冲突报价仍为 0/12。

在[新增干扰金额实验](docs/distractions.md)中，12 组虚构商品只多写一笔无关金额。混合方案原始字段 F1 为 82.61%，但两次售价都答对的只有 4 组，复核候选阶段为 9 组。该实验与 30 条措辞样本单独计分。

[批量导入预检](docs/api.md#批量导入预检)会标出重复字段、类目和格式问题。点击 JSONL 行号选中原文，修改后再整批提交。[查看示例](docs/screens/import-check.png)

退回后可[补交供应商确认的完整资料](docs/api.md#退回后补交)，保留原批次的处理记录，再复核新批次。[查看改价前后对照](docs/screens/correction.png)。全部入库后，可在原批次「复核小结」里[按原顺序整批导出](docs/api.md#补交核对与整批导出)。

导出的 109 元来自哪一次补交？[下载入库证据并离线核对](docs/api.md#离线核对入库证据)，按原商品顺序查看每次退回原因，逐项重算最终售价与规格的原文出处。

点开[核对金额](docs/prices.md#逐笔核对金额)，逐项查看原价、运费、外币和实际报价。点金额可回到原文，草稿内容保持不变。

供应商用斜杠分隔标签时，工作台仍能保留 165/88A 这类尺码。可在[原规则与现规则对照](docs/wording.md#斜杠分隔的供货清单)中核对 U02、U14、U23 的逐项差别。

## 初版模型实际表现

在 Apple M1 Pro 16 GB 上完成 96 步 LoRA，训练 1,081,344 个参数。模型更擅长按约定格式输出，遇到自由文案仍会错配字段。下表为**业务校验前**的逐字段严格匹配 F1。

| 虚构资料 | 标签规则 | Qwen 原始基座 | Qwen + LoRA |
|---|---:|---:|---:|
| 模板留出集，12 条，101 个字段 | 0.6711 | 0.6105 | **0.9592** |
| 手写压力集，9 条，47 个字段 | **0.5231** | 0.3492 | 0.5000 |

[同品改写实验](docs/forms.md)对 12 件新虚构商品分别写标准标签、别名标签和手写文案，共 36 条输入。原始字段 Micro-F1 从基座的 42.25% 提升到 LoRA 的 75.12%，标签规则为 80.00%。单看手写文案三者分别为 20.00%、38.71% 和 0%。在「模型对比 → 同品改写」逐件检查三种写法。

[可选规则分流](docs/forms.md#根据输入决定是否调用模型)在同一组改写样本上将 LoRA 调用从 36 次降到 12 次，系统字段 F1 为 81.55%。该方案根据本组结果设计，未做独立盲测。

[售价对照实验](docs/prices.md)在 9 组手写改价样本上复跑三个引擎。LoRA 常把「售价」原样当作字段名。严格校验后通过 1 组，增加原文别名核对后复核候选通过 4 组，标签规则通过 6 组。这些样本参与了规则设计。

压力集包含运费、定金、否定属性、冲突售价和干扰指令。各组样本都很少，不能据此估算真实业务准确率或节约工时。CUDA 4 位 QLoRA 已提供实现与配置，本次未在 GPU 上跑该方案。查看[逐条原始预测](docs/results/)和[训练记录](docs/results/history.jsonl)。

## 复核到一半，能否先处理下一件？

可以。试着清空示例保温杯的包装字段，切到衬衫再回来，点「校验草稿」。页面会显示变更和标准化结果。确认入库前可随时恢复抽取值，批准后在「处理记录」核对修改。草稿仅当前页面暂存，刷新后丢失。[查看复核截图](docs/screens/review-draft.png) · [接口与边界](docs/api.md#复核草稿与变更记录)

## 哪些字段需要人工改动？

在示例批次清空保温杯的包装后入库，退回缺少售价的衬衫，保留充电器待处理。点「复核小结」按包装筛选，可回到改动过的商品，也能下载不含原文和取值的整批 JSON。此时只有保温杯进入修改率分母。[查看截图与口径](docs/api.md#复核小结)

## 看懂分数为什么变化

进入「模型对比」选择手写压力集，在「字段误差分析」切换 LoRA 的校验阶段。校验前命中 21 / 47 个标注字段，校验后命中 4 / 47。点「价格」再点 C01，查看无法解析的原始输出如何造成漏填。分析支持下载 JSON，复用存档即可运行。[查看实测截图](docs/screens/field-errors.png) · [逐字段计分方法](docs/api.md#字段误差分析)

## Docker 三分钟体验

在安装了 Docker Compose 的机器上运行。首次构建需要联网。此入口固定使用标签规则，免密钥、免权重，模型对比页读取本机实验留档。

```sh
git clone https://github.com/zongjiandajj/qinghe-product-extraction.git
cd qinghe-product-extraction
docker compose up --build --wait
```

打开[上架工作台](http://127.0.0.1:18765/)。

1. 选择「新建任务 → 批量导入 → 加载 3 条示例 → 开始抽取」。也可上传 [JSON 样例](examples/products.json) 或逐行 JSONL。
2. 选保温杯，点容量字段定位原文。试着把品牌改成原文没有的值，确认拦截。恢复“森屿”，核对“单手开盖”，入库后下载 CSV，看到 `480 mL` 和 `129.00`。
3. 衬衫只有原价，退回并填写“缺少售价”。充电器有两种价格，核对冲突与原始输出。导出只含已通过的商品。
4. 在「模型对比」切到手写压力集，查看 C07 怎样把指令误当品牌。通过「任务记录」返回批次。

停止时运行 `docker compose down`，数据保存在独立卷。服务面向可信单机，未配置账号系统，请勿直接暴露到公网。

## 在 Mac 上运行真实模型

在仓库根目录执行，首次需下载约 1 GB 基座和额外依赖。已安装 Python 3.11 且 MPS 可用时可直接执行下列命令。若已训练可跳过训练步骤。

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-ml.txt
python -m scripts.download
python -m scripts.train --config configs/mps.json --base models/base --output runs/mps
ENGINE=adapter DEVICE=mps BASE_MODEL=models/base ADAPTER=runs/mps/best ./scripts/start.sh
```

打开[本机工作台](http://127.0.0.1:18764/)，右上角应显示 **Qwen2.5 + LoRA**。只运行基座可省略训练并使用 `ENGINE=base DEVICE=mps BASE_MODEL=models/base ./scripts/start.sh`。实际权重和数据库均留在本机。其他系统和 GPU 训练见[环境说明](docs/training.md)。

## 一件商品的去向

```mermaid
flowchart LR
    A[输入文本与上架类目] --> B[预处理]
    B --> C[模型或标签规则]
    C --> L[核对原文别名并保留原始输出]
    L --> D{JSON Schema}
    D -->|通过| E[原文定位与标准化]
    D -->|失败| F[保留原输出]
    F -->|重试| C
    F -->|手工摘录| G[人工复核]
    E --> G
    G -->|退回| H[记录原因]
    G -->|提交字段| I{再次验证原文与必填项}
    I -->|异常| G
    I -->|合格| J[商品库]
    J --> K[CSV / JSON]
```

- `app/domain.py` 定义杯壶、服饰、数码的字段契约，处理货币、容量、功率、缺失项和原文证据。
  - 用合成资料“电池能量65Wh，实际输出65W”演示复核，功率证据只能落在后一个数字。只有电池能量时，手填 65W 也无法通过。
  - 多个容量或功率标签按单位换算后比较。0.065kW 和 65W 可保留原文摘录，数值不一致或有无效标签时仍需核实。
- `app/main.py` 与 `app/store.py` 负责 HTTP 接口、持久任务、并发复核和审核记录。单批上限 50 条，单模型串行执行。
- `app/inference.py` 与 `scripts/` 共享训练和推理模板。`configs/` 保存两套训练参数，`data/` 收录虚构样本。
- `app/static/` 提供[复核台](docs/screens/conflict.png)与[对照实验](docs/screens/compare.png)。`tests/` 重算归档预测、验证并发和异常分支。

[任务记录](docs/api.md#查找历史批次)支持按原文、批次号和复核状态查找，点击批次直接回到匹配商品。[真实 LoRA 复核演示](docs/prices.md#走一遍真实模型复核)覆盖标签别名、冲突退回和导出。

## 回归测试

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
ruff check app scripts tests
node --check app/static/app.js
```

[GitHub Actions](https://github.com/zongjiandajj/qinghe-product-extraction/actions) 执行离线回归和容器健康检查，不下载模型。[验收记录与边界](docs/report.md)说明哪些结果来自真实模型。

青禾系列 · [客服智能陪练](https://github.com/zongjiandajj/qinghe-coach) · [知识库与政策问答](https://github.com/zongjiandajj/qinghe-policy-rag) · **商品上架信息抽取**
