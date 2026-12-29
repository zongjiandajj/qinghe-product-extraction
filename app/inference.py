import json
import re
from pathlib import Path

from app.domain import clean, prompt, review_fields, rules, schema, segments, tagged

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


class Hybrid:
    """Use rules only for complete, unambiguous, fully tagged records."""

    def __init__(self, adapter):
        self.adapter = adapter

    @staticmethod
    def decision(item):
        text = clean(item.text)
        parts = segments(text)
        pairs = tagged(text)
        # One recognized, unique key per segment. Never discard a free-text tail.
        if not pairs:
            return "adapter", "未找到可用标签"
        if len(parts) != len(pairs):
            return "adapter", "存在重复标签或未识别的片段"
        if not pairs.keys() <= schema(item.category)["properties"].keys():
            return "adapter", "部分标签不属于当前类目"
        if any(p.count(":") != 1 or re.search("[,!?，！？]", p) for p in parts):
            return "adapter", "标签内还包含其他语句或分隔符"
        try:
            checked = review_fields(item, rules(item))
        except ValueError:
            return "adapter", "标签结果不符合字段规范"
        if checked["issues"]:
            return "adapter", "字段证据或格式未通过校验"
        if checked["required_missing"]:
            return "adapter", "缺少必填项 " + "、".join(checked["required_missing"])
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
