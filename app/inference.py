import json
import re
from pathlib import Path

from app.domain import clean, inspect, prompt, rules, schema, tagged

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

    def select(self, item):
        text = clean(item.text)
        parts = [p for p in re.split(r"[;|\n。]", text) if p.strip()]
        pairs = tagged(text)
        # One recognized, unique key per segment. Never discard a free-text tail.
        if (
            not pairs
            or len(parts) != len(pairs)
            or not pairs.keys() <= schema(item.category)["properties"].keys()
            or any(p.count(":") != 1 or re.search("[,!?，！？]", p) for p in parts)
        ):
            return "adapter", self.adapter
        raw = rules(item)
        try:
            checked = inspect(item, raw)
        except ValueError:
            return "adapter", self.adapter
        if checked["issues"] or checked["required_missing"]:
            return "adapter", self.adapter
        return "rules", rules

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
