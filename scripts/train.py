"""Single-device supervised fine-tuning. Only assistant tokens contribute to loss."""

import argparse
import json
import random
import time
from pathlib import Path

from app.domain import Item
from app.inference import REPO, REV, answer, prefix, source
from scripts.dataset import read


def encode(tok, row, limit):
    item = Item(category=row["category"], text=row["text"])
    context = tok.encode(prefix(tok, item), add_special_tokens=False)
    target = tok.encode(answer(row["gold"]), add_special_tokens=False) + [tok.eos_token_id]
    if len(context) + len(target) > limit:
        raise ValueError(f"超长样本 {row['id']}，请检查长度，禁止截断标签")
    return context + target, [-100] * len(context) + target


def training_rows(cfg):
    from scripts.wording import rephrase

    rows = read("train")
    variant = cfg.get("wording", "original")
    if variant == "varied":
        rows = [rephrase(r) for r in rows]
    elif variant != "original":
        raise ValueError("未知训练输入版本")
    order = cfg.get("target_order", "canonical")
    if order == "canonical":
        return rows
    if order == "mention":
        from scripts.key_order import by_mention

        return [by_mention(row) for row in rows]
    raise ValueError("未知训练目标字段顺序")


def run(cfg, base, output, save_step=None):
    if save_step is not None and not 1 <= save_step <= cfg["steps"]:
        raise ValueError("额外检查点必须在训练步数范围内")

    import torch
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, AutoTokenizer, set_seed

    device = cfg["device"]
    quant = cfg["mode"] == "qlora"
    if quant and (device != "cuda" or not torch.cuda.is_available()):
        raise RuntimeError("QLoRA 配置需 CUDA 设备")
    set_seed(cfg["seed"])
    rng = random.Random(cfg["seed"])
    dtype = torch.bfloat16 if quant and torch.cuda.is_bf16_supported() else torch.float16
    options = source(base)
    tok = AutoTokenizer.from_pretrained(base, **options)
    train, valid = (
        [encode(tok, r, cfg["max_length"]) for r in rows]
        for rows in (training_rows(cfg), read("validation"))
    )
    if quant:
        from transformers import BitsAndBytesConfig

        options.update(
            device_map={"": 0},
            quantization_config=BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_use_double_quant=True,
                bnb_4bit_compute_dtype=dtype,
            ),
        )
    model = AutoModelForCausalLM.from_pretrained(base, dtype=dtype, **options)
    if quant:
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    else:
        model.to(device)
    model.config.use_cache = False
    model = get_peft_model(
        model,
        LoraConfig(
            task_type="CAUSAL_LM",
            r=cfg["rank"],
            lora_alpha=cfg["alpha"],
            lora_dropout=0.05,
            target_modules=cfg["targets"],
            bias="none",
        ),
    )
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=cfg["lr"])
    output.mkdir(parents=True, exist_ok=False)
    (output / "run.json").write_text(
        json.dumps(
            dict(
                config=cfg,
                base=base,
                revision=REV,
                trainable=sum(p.numel() for p in params),
                torch=torch.__version__,
                **({"save_step": save_step} if save_step is not None else {}),
            ),
            indent=2,
        )
    )

    def loss(pair):
        ids, labels = pair
        return model(
            input_ids=torch.tensor([ids], device=device),
            labels=torch.tensor([labels], device=device),
        ).loss

    start = time.perf_counter()
    order = []
    best = float("inf")
    with (output / "history.jsonl").open("w") as log:
        for step in range(1, cfg["steps"] + 1):
            model.train()
            opt.zero_grad(set_to_none=True)
            total = 0
            for _ in range(cfg["accumulate"]):
                if not order:
                    order = train.copy()
                    rng.shuffle(order)
                value = loss(order.pop()) / cfg["accumulate"]
                value.backward()
                total += value.item()
            torch.nn.utils.clip_grad_norm_(params, 1.0, error_if_nonfinite=True)
            opt.step()
            metrics = dict(step=step, loss=round(total, 5))
            if step % cfg["eval_every"] == 0 or step == cfg["steps"]:
                model.eval()
                with torch.no_grad():
                    score = sum(loss(pair).item() for pair in valid) / len(valid)
                metrics["val_loss"] = round(score, 5)
                if score < best:
                    best = score
                    model.save_pretrained(output / "best", save_embedding_layers=False)
                    (output / "best_step.txt").write_text(str(step))
            if step == save_step:
                model.save_pretrained(output / f"step-{step}", save_embedding_layers=False)
            metrics["seconds"] = round(time.perf_counter() - start, 2)
            print(json.dumps(metrics), flush=True)
            print(json.dumps(metrics), file=log, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--config", default="configs/cuda.json")
    p.add_argument("--base", default=REPO)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--save-step", type=int, help="额外保存指定步数的适配器，不改变验证集选优")
    args = p.parse_args()
    run(json.loads(Path(args.config).read_text()), args.base, args.output, args.save_step)
