# 数据、监督微调与推理

基座为 [Qwen2.5-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/tree/7ae557604adf67be50417f59c2c2f167def9a775)。模型文件、适配器、运行目录均不进 Git。项目针对这个固定基座，未验证其他模型。

## 数据准备

在仓库根目录使用 Python 3.11。安装基础依赖后可运行 `python -m scripts.dataset` 重新生成 train、validation、test 三个 JSONL。运行 `git diff -- data` 检查复现。此操作会重写三个合成集，个人数据请另存。

| 文件 | 条数 | 来源及用途 |
|---|---:|---|
| train.jsonl | 192 | 每个上架类目 8 种具体品类，每品类 8 条，训练 |
| validation.jsonl | 12 | 每类目另取 2 种品类，每品类 2 条，按 loss 选检查点 |
| test.jsonl | 12 | 再留出 2 种品类，每品类 2 条，冻结后推理 |
| challenge.jsonl | 9 | 训练完成后手写的虚构压力资料，专门找失败模式，不参与优化权重 |

生成器先采样结构化字段，再渲染成带标签或自然语言的输入，随机删去若干属性。固定随机种子 773。三份生成集的具体品类无交集，验证和测试使用新品牌及开头句式，但模板、词表和数值分布仍高度相似。verify 检查规范化文本重复、跨集品类重叠和金标证据。合成组合可能不符合真实产品常识，例如材质与品名不一致。金标评价忠实摘录。手写集记录了促销、外币、定金和干扰指令，由作者直接给出目标字段，未做独立双人标注。

每行含 id、category、text、gold。category 由运营提供，约束输出字段集合。gold 仅包含规范化文本里明确出现的字符串。价格保留货币符号或“元”，日期、单位等交给服务层转换。原价、运费、美元报价、未明确价格和冲突价格不作售价。

## M1 Pro · 已实际执行的 LoRA 路径

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-ml.txt
python -m scripts.download
python -m scripts.train --config configs/mps.json --base models/base --output runs/mps
```

本次运行在 macOS arm64、MPS、PyTorch 2.12.1、Transformers 5.22.2、PEFT 0.19.1。权重通过固定 revision 直接下载，在本地校验。`scripts.download` 使用 Hub 下载缺少的文件再校验权重，允许已有本地目录。网络受限时可在联网机器准备同版本完整目录后复制。权重 SHA-256 为 `fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe`。

训练入口在 [scripts/train.py](../scripts/train.py)。共享 [prompt](../app/domain.py) 与聊天模板。输入序列为提示词、紧凑 JSON 和 EOS。提示词标签均设为 -100，仅监督回答和终止符。长度超过 640 tokens 就报错，避免截断为不完整 JSON。每次前向处理一条样本。随机种子 42，冻结基座并只向 AdamW 传入可训练参数，梯度范数上限 1，dropout 0.05。

MPS 使用 FP16 基座，注意力 q/k/v/o 四类投影上训练 rank 8、alpha 16 的 LoRA。学习率 0.00025，96 次更新，无累积，共看过打乱后训练集的一半。每 32 步对 12 条验证样本分别求 loss 后取算术平均，仅保存最低点。结果目录必须不存在。已有 runs/mps 时请换名，并同步更改推理路径。非确定性硬件可能产生差异。

## Linux 单卡 CUDA · 4 位 QLoRA 方案，尚未实测

在有 NVIDIA GPU 的干净 Python 3.11 环境执行。先确保 torch 可识别 CUDA，驱动与所装 PyTorch、bitsandbytes 兼容。此方案没有本机可核实的显存峰值、耗时或效果记录。

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-cuda.txt
python -c "import torch, bitsandbytes; assert torch.cuda.is_available(); print(torch.cuda.get_device_name(0))"
python -m scripts.download
CUDA_VISIBLE_DEVICES=0 python -m scripts.train --base models/base --config configs/cuda.json --output runs/cuda
```

[CUDA 配置](../configs/cuda.json)选择 NF4、双重量化、支持时 BF16 计算，否则 FP16。调用 prepare_model_for_kbit_training 开启梯度检查点。除注意力投影外覆盖 gate/up/down，rank 16、alpha 32，学习率 0.0002。微批 1，累积 4 步，144 次更新等效遍历 3 轮。设备检查不通过会终止。显存不足可先缩减目标模块和 rank，缩短最大长度前先检查所有序列。

## 对照评测与服务加载

```sh
export HF_HUB_OFFLINE=1
DEVICE=mps
RUN=runs/mps
for SPLIT in test challenge; do
  python -m scripts.evaluate --kind rules --split "$SPLIT" --out "$RUN/$SPLIT-rules.json"
  python -m scripts.evaluate --kind base --device "$DEVICE" --base models/base --split "$SPLIT" --out "$RUN/$SPLIT-base.json"
  python -m scripts.evaluate --kind adapter --device "$DEVICE" --base models/base --adapter "$RUN/best" --split "$SPLIT" --out "$RUN/$SPLIT-adapter.json"
done
ENGINE=adapter DEVICE="$DEVICE" BASE_MODEL=models/base ADAPTER="$RUN/best" ./scripts/start.sh
```

使用 GPU 实验产物时，将上述 DEVICE 换成 cuda、RUN 换成 runs/cuda。推理阶段分别加载相同精度基座和基座加 PEFT 适配器，CUDA 推理也加载 FP16 基座，4 位只用于该训练方案。基座与适配器均为贪心解码，最多 256 个新 token，不套用规则补字段。记录包含输入、金标、原始回复、单条毫秒数和聚合指标。Web 的对比页展示仓库内固定记录，重新评测默认另存，避免混淆。

## 输入措辞对照实验

原适配器保留在 runs/mps，不覆盖旧的 96 步实验。新实验只考察更换部分训练输入措辞的影响。下列设计和测试文件先于推理结果提交。

- [对照组](../configs/original.json)沿用原来的 192 条训练文本。[改写组](../configs/varied.json)通过[确定性改写](../scripts/wording.py)保留 48 条，替换 72 条为别名标签，72 条为短句。训练样本次序、类目、每条目标 JSON 和训练步数一致。改写会改变输入长度，不能认为两组消耗的 token 数相同。
- 两组都从原始基座开始，种子 42，LoRA rank 8，每步一条，训练 192 步，每 32 步在同一组 12 条验证资料上计算平均 loss，分别保留最低点。训练和验证不读新测试集。
- [测试输入和标注](../data/unseen.jsonl)包括 30 个新的具体品类，每个上架类目 10 条。按别名标签 12 条、自然文案 12 条和不应抽取售价 6 条分组。最后一组包括定金、原价、价格冲突、区间和外币。全部为人工设计的虚构情境，单一标注来源，无外部盲审。
- 主要指标为 30 条原始输出的严格键值 Micro-F1，按组分别看漏填和多填。另列标签规则、未微调基座和已有 96 步适配器作为参考。拒绝将无效 JSON 当作正确省略售价。各组只运行一次种子，保留下降项。

在已准备本地权重的 Mac 仓库根目录执行。输出目录需为新目录，防止覆盖。

```sh
export HF_HUB_OFFLINE=1
for variant in original varied; do
  python -m scripts.train --config "configs/$variant.json" \
    --base models/base --output "runs/wording/$variant"
done
```
