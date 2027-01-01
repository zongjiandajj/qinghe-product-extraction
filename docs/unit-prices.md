# 89 元/件，2 件起订，能按 89 元单件上架吗？

本项目的价格栏只记录无需附加条件的普通单件售价。若把“89 元/件，2 件起订”缩成 89 元，会丢掉最低购买量。现在点击「核对金额」可同时定位原文中的金额和起订条件。手工填入 89 元也不能绕过校验。确认条件后，应由供应商补充准确的单件售价。

对于“售价：89元／件”，模型如果原样给出“89元/件”，仅在原文只有一处可用报价、金额与单位完全相符且无冲突时，才将候选缩为可追溯的“89元”。审核人仍需确认。遇到整箱、多件、按重量计价不做除法。按件标示后仍要核查区间、撤回、会员和起订信息。只覆盖已识别的中文表达和单位，不解释跨段合同条款。

## 在模型对比页重放

点「计价单位 · 12 组」，选择固定顺序 LoRA，再点「查看原误放行」。第一组 UQ02 中，原复核放过了“76元每公斤”和“76元／只起”，现复核分别提示单位和区间。按钮按商品去重，5 件商品对应 6 行误放行。切到 UQ11 看“72元一个”，即便售价正确，漏掉功率仍不能送审。

混合分流列仅模拟选路。48 条中 12 条使用当前标签规则，其余沿用已有 LoRA 输出。两种组合的明确单件均为 12/12 可送审，非单件及受限均为 0/24 误放行。这个页面不加载模型，也不创建商品任务。下载的 JSON 含逐条路径、原始输出及当前阻断原因。

[桌面演示](screens/units-1440.png) · [手机演示](screens/units-390.png)

## 锁定原始输出，比较两次复核

[12 组新编商品](../data/unit_prices.jsonl)各生成四行，依次为普通价、带单件单位、非单件计价、单件后附限制或不确定条件。半数有冒号，半数没有。每个模型只输入品类和商品资料。基线为 [305ced8](https://github.com/zongjiandajj/qinghe-product-extraction/commit/305ced8f769c339b982a5d3069e1c48549c8d383) 的本机规则和两组已有 LoRA，分别使用 CPU 与 Apple MPS。共保存 144 份输出，表中箭头两侧使用相同输出。

| 冻结记录 | 普通价可送审 /12 | 明确单件可送审 /12 | 非单件误放行 /12 | 受限或不确定误放行 /12 |
| --- | ---: | ---: | ---: | ---: |
| [rules](results/unit-prices/rules.json) | 6 → 6 | 0 → 6 | 0 → 0 | 0 → 0 |
| [varied](results/unit-prices/varied.json) | 12 → 12 | 4 → 11 | 4 → 0 | 2 → 0 |
| [mention](results/unit-prices/mention.json) | 12 → 12 | 2 → 12 | 2 → 0 | 3 → 0 |

可送审要求无校验问题且必填字段齐全，仍须人工审批。误放行指本应拦截的输入达到上述条件。表格不代表所有字段正确率。varied 的 UQ11-unit 仍缺少功率。两组模型各有 3、1 条原始输出未通过结构校验，均保留在分母中。样本参与了规则调试，不能估算真实商品误放行率。

## 复现

运行以下测试可在不联网、不加载权重的情况下核查输入指纹、基线汇总和当前结果。基线 JSON 中的 summary 和 details 保留旧值。

```bash
python -m pytest -q tests/test_unit_prices.py
python - <<'PY'
import json
from pathlib import Path
from scripts.unit_prices import ARMS, MODES, cases, score_cases
for name in ARMS:
    batch = json.loads(Path("docs/results/unit-prices", name + ".json").read_text())
    print(name, batch["summary"]["ready"], score_cases(batch, cases(), MODES)["summary"]["ready"])
PY
```

按[微调复现](training.md)准备本机权重后，在 Apple Silicon 上用新目录重新生成。此操作使用当前版本抽取器，结果可能与冻结记录不同，脚本拒绝覆盖已有文件。

```bash
for arm in rules varied mention; do
  HF_HUB_OFFLINE=1 python -m scripts.unit_prices "$arm" --out /tmp/qinghe-unit-run
done
```
