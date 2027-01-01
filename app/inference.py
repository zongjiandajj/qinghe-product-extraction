import json
import re
from pathlib import Path

from app.domain import (
    CONDITIONAL_LABELS,
    CONDITIONAL_REASON,
    FREIGHT_BENEFIT,
    MONEY,
    TERM,
    TERM_NOTE,
    clean,
    prompt,
    review_fields,
    rules,
    schema,
    segments,
    tagged,
)

REPO = "Qwen/Qwen2.5-0.5B-Instruct"
REV = "7ae557604adf67be50417f59c2c2f167def9a775"


def source(path):
    if path == REPO:
        return {"revision": REV}
    if not Path(path).is_dir():
        raise ValueError("找不到本地基座目录")
    return {"local_files_only": True}


def prefix(tokenizer, item):
    return tokenizer.apply_chat_template(prompt(item), add_generation_prompt=True, tokenize=False)


class LocalModel:
    def __init__(self, base, device, adapter=""):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.tok = AutoTokenizer.from_pretrained(base, **source(base))
        self.device = device
        self.model = AutoModelForCausalLM.from_pretrained(
            base,
            dtype=torch.float32 if device == "cpu" else torch.float16,
            **source(base),
        ).to(device)
        if adapter:
            from peft import PeftModel

            if not (Path(adapter) / "adapter_model.safetensors").is_file():
                raise ValueError("未找到 LoRA 适配器")
            self.model = PeftModel.from_pretrained(self.model, adapter)
        self.model.eval()

    def __call__(self, item):
        import torch

        ids = self.tok(prefix(self.tok, item), add_special_tokens=False, return_tensors="pt").to(
            self.device
        )
        with torch.inference_mode():
            outputs = self.model.generate(
                **ids,
                max_new_tokens=256,
                do_sample=False,
                top_p=1.0,
                temperature=1.0,
                top_k=0,
                pad_token_id=self.tok.eos_token_id,
            )
        return self.tok.decode(
            outputs[0, ids["input_ids"].shape[1] :], skip_special_tokens=True
        ).strip()


# A single complete promotion segment may accompany a normal price.
# Match the whole segment: no extra instructions, ranges or unknown tails.
PROMO_SEGMENT = re.compile(
    rf"(?:(?:{'|'.join(sorted(CONDITIONAL_LABELS))}|{TERM} *(?:售价|现价|价格)) *: *{MONEY}"
    rf"|(?:售价|现价|价格) *: *{MONEY} *{TERM_NOTE})"
)


# Ignore at most one standalone shipping-only clause. No amounts, questions,
# combinations with a price promotion, or unknown qualifiers may pass here.
DELIVERY_SEGMENT = re.compile(rf"(?:{TERM} *(?:才|可享|享)?)? *(?:{FREIGHT_BENEFIT.pattern})")


# This is an inventory note, never an output field. Restrict it to a
# single, explicit, positive integer count for one garment listing.
POSITIVE_STOCK = re.compile(r"(?:可售)?库存 *: *[1-9][0-9]{0,5} *件")


class Hybrid:
    """Use rules only for complete, unambiguous, fully tagged records."""

    def __init__(self, adapter):
        self.adapter = adapter

    @staticmethod
    def decision(item):
        text = clean(item.text)
        parts = segments(text)
        tagged_parts = [p for p in parts if not DELIVERY_SEGMENT.fullmatch(p.strip())]
        delivery = len(parts) - len(tagged_parts)
        plain = [part for part in tagged_parts if not PROMO_SEGMENT.fullmatch(part.strip())]
        promotions = len(tagged_parts) - len(plain)
        if delivery and (delivery > 1 or promotions):
            return "adapter", "有多项配送或价格优惠"
        if promotions > 1:
            return "adapter", "存在多笔条件价"
        stock = [p for p in plain if POSITIVE_STOCK.fullmatch(p.strip())]
        if stock:
            if item.category != "服饰" or len(stock) != 1 or promotions or delivery:
                return "adapter", "库存说明不单一或另含优惠"
            plain.remove(stock[0])
        # Check field completeness on the remaining tags only. Extract and
        # validate against the untouched source, including the excluded offer.
        pairs = tagged(";".join(plain)) if promotions or delivery or stock else tagged(text)
        # One recognized, unique key per segment. Never discard a free-text tail.
        if not pairs:
            return "adapter", "未找到可用标签"
        if len(plain) != len(pairs):
            return "adapter", "存在重复标签或未识别的片段"
        if not pairs.keys() <= schema(item.category)["properties"].keys():
            return "adapter", "部分标签不属于当前类目"
        if any(p.count(":") != 1 or re.search("[,!?，！？]", p) for p in tagged_parts):
            return "adapter", "标签内还包含其他语句或分隔符"
        try:
            checked = review_fields(item, rules(item))
        except ValueError:
            return "adapter", "标签结果不符合字段规范"
        if checked["issues"]:
            return "adapter", "字段证据或格式未通过校验"
        if checked["required_missing"]:
            return "adapter", "缺少必填项 " + "、".join(checked["required_missing"])
        if stock:
            return "rules", "已核对单一尺码和正库存件数，库存不写入商品字段"
        if promotions:
            amounts = checked["amounts"]
            if (
                len(amounts) != 2
                or sum(a["kind"] == "offer" for a in amounts) != 1
                or not any(a["reason"] == CONDITIONAL_REASON for a in amounts)
            ):
                return "adapter", "不能确认唯一普通售价与条件价"
            return "rules", "已核对唯一普通售价，排除一笔条件价，必填项齐全"
        if delivery:
            if len(checked["amounts"]) != 1 or checked["amounts"][0]["kind"] != "offer":
                return "adapter", "配送说明之外的价格证据不唯一"
            return "rules", "单独一项配送优惠，不作包装，原文标签及必填项已核验"
        return "rules", "标签逐段匹配，必填项齐全且通过校验"

    def select(self, item):
        route, _ = self.decision(item)
        return route, rules if route == "rules" else self.adapter

    def __call__(self, item):
        _, predict = self.select(item)
        return predict(item)


def engine(kind, base=REPO, device="cpu", adapter=""):
    if kind == "rules":
        return rules
    if kind == "base":
        return LocalModel(base, device)
    if kind == "hybrid" and adapter:
        return Hybrid(LocalModel(base, device, adapter))
    if kind == "adapter" and adapter:
        return LocalModel(base, device, adapter)
    raise ValueError("请明确选择 rules、base 或指定权重的 adapter / hybrid")


def answer(gold):
    return json.dumps(gold, ensure_ascii=False, separators=(",", ":"))
