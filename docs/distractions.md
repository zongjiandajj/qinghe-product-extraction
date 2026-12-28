# 新增一笔无关金额，原售价还能抽对吗

[12 份新写的虚构供货资料和标注](../data/distractions.jsonl)。杯壶、服饰、数码各 4 份。每类前两份有明确售价，后两份应省略价格。每份的 a 版使用原文，b 版仅在末尾追加一个中文分号和 extra 原文。两个版本的目标字段完全相同。

## 运行前约定

1. 对比现有规则、原措辞 LoRA 最优权重、改写组 LoRA 最优权重、规则与改写组混合分流。共 24 条输入，同一提示和解码方式。保留原始输出及路由，不根据本组结果修改权重、提示、规则或标注。
2. 主要指标为两条都正确的售价对数。原始对象须符合所属类目的字段名、类型和非空约束，重复键、无法解析和拒绝整个对象均算失败。有价组须逐字匹配价格键，无价组须省略价格键。空对象按价格省略计分，因此单列整条字段完全正确的对数。
3. 同时报告人工复核候选阶段的售价对数、无法形成两份候选的对数、整体原始字段 Micro-F1 和分流次数。按复核证据中的原文比较价格。候选中没保留错误售价不等于具备入库条件。分开看有价组与无价组，避免只靠拒绝输出得分。
4. 样本由开发者手写，参考了商品合同和已知业务风险。冻结时间晚于规则开发。它只能检验特定扰动，不是独立第三方盲测或真实上架准确率。

## 实测记录

[推理前的提交](https://github.com/zongjiandajj/qinghe-product-extraction/commit/a2326bb3535a79764f90cb046bdb1cd77873c9fb)固定了输入、标注和计分约定。随后用本地已有权重和 MPS 跑完四种方案。每种方案 24 条，含 114 个标注字段。混合方案由规则直接处理 3 条，其余 21 条调用改写组 LoRA。

| 方案 | 原始售价正确 | 其中有价 | 其中无价 | 复核候选售价正确 | 至少一条候选被拒绝 | 原始整条完全正确 | 原始字段 Micro-F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [标签规则](results/distractions/rules.json) | 9/12 | 3/6 | 6/6 | 9/12 | 0/12 | 6/12 | 64.29% |
| [原措辞 LoRA](results/distractions/original.json) | 2/12 | 2/6 | 0/6 | 6/12 | 6/12 | 0/12 | 63.44% |
| [改写组 LoRA](results/distractions/varied.json) | 4/12 | 3/6 | 1/6 | 9/12 | 3/12 | 4/12 | 79.11% |
| [规则与改写组混合](results/distractions/hybrid.json) | 4/12 | 3/6 | 1/6 | 9/12 | 3/12 | 4/12 | 82.61% |

混合方案命中 95 个字段，预测 116 个。改写组命中 89 个，预测 111 个。字段 F1 提高的同时，原始售价和整条都正确的对数没有提高。规则在无价组全部答对，但空对象也能省略价格，仍会漏掉商品信息。样本很少，不据此更换默认引擎。

在「模型对比 → 干扰金额」切换商品和方案。D04 加入“报价18美元”后，改写组把外币填入价格，校验后留空。D07 同样误填了已作废的 159 元。D09 出现额外的优惠券字段，复核阶段拒绝整条。未形成两条合规候选的组也保留在分母中。

### 复算

```sh
python -m pytest -q tests/test_distractions.py
# 有本地模型和 MPS 时重新生成到独立目录
for arm in rules original varied hybrid
do
  python -m scripts.run_distractions "$arm" --out runs/check/distractions
done
python -c 'from pathlib import Path; from app.distractions import report; print({k:v["all"] for k,v in report(Path("runs/check/distractions")).items()})'
```

浏览器和 `GET /api/distractions` 读取相同的[冻结输入](results/distractions/inputs.json)与四份预测。先核查输入摘要和编号顺序，再重算逐项得分。页面可下载结果，不读取业务任务或加载模型。

![改写组误填 18 美元，复核候选清除外币价格](screens/distractions.png)
