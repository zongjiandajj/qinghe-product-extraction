"""Fetch just the files needed to run the pinned checkpoint offline."""

import hashlib
from pathlib import Path

from huggingface_hub import hf_hub_download

from app.inference import REPO, REV

CHECKSUM = "fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe"
FILES = "config.json generation_config.json tokenizer.json tokenizer_config.json merges.txt vocab.json model.safetensors".split()


def fetch():
    folder = Path("models/base")
    for name in FILES:
        if not (folder / name).exists():
            hf_hub_download(REPO, name, revision=REV, local_dir=folder)
    with (folder / "model.safetensors").open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != CHECKSUM:
            raise ValueError("基座校验失败，请检查 models/base 目录并重新下载")
    print(REPO, REV, "模型权重校验通过")


if __name__ == "__main__":
    fetch()
