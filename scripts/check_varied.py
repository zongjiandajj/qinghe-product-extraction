"""Exercise a correct extraction and a duplicate-key response in a temporary catalog."""

import argparse
import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import create_app


def check(live):
    rows = json.loads(Path("docs/results/wording-varied.json").read_text())["rows"]
    by_id = {r["id"]: r for r in rows}
    cases = [by_id["U01"], by_id["U17"]]
    outputs = {row["text"]: row["raw"] for row in cases}
    batch = {"items": [dict(category=row["category"], text=row["text"]) for row in cases]}
    env = dict(DEVICE="mps", BASE_MODEL="models/base", ADAPTER="runs/wording/varied/best")
    if live and not all(Path(env[key]).is_dir() for key in ("BASE_MODEL", "ADAPTER")):
        raise FileNotFoundError("请先在本地准备基座并训练改写组")

    with TemporaryDirectory() as tmp, patch.dict(os.environ, env):
        app = create_app(
            Path(tmp) / "catalog.db",
            kind="adapter" if live else "replay",
            predict=None if live else lambda item: outputs[item.text],
        )
        with TestClient(app) as client:
            job = client.post("/api/jobs", json=batch).raise_for_status().json()["id"]
            url = f"/api/jobs/{job}"
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                data = client.get(url).raise_for_status().json()
                if data["finished"] == 2:
                    break
                time.sleep(0.1)
            else:
                raise TimeoutError("未能在两分钟内完成两条样本")
            first, second = data["items"]
            assert [r["raw"] for r in data["items"]] == [r["raw"] for r in cases], "与存档输出不同"
            assert first["status"] == "review"
            assert second["status"] == "failed" and "键唯一" in second["error"]
            assert client.get(url + "/export").status_code == 409
            fields = {k: v["quote"] for k, v in first["report"]["evidence"].items()}
            assert fields == cases[0]["gold"]
            for item, body in [
                (first, dict(action="approve", fields=fields)),
                (second, dict(action="reject", note="重复尺码，需重新核对供应商原文")),
            ]:
                client.post(
                    f"/api/items/{item['id']}/decision",
                    json=dict(body, version=item["version"]),
                ).raise_for_status()
            summary = client.get(url + "/summary").raise_for_status().json()
            assert summary["counts"]["unchanged"] == summary["counts"]["rejected"] == 1
            exported = client.get(url + "/export").raise_for_status().json()
            assert [r["id"] for r in exported] == [first["id"]]
            return summary["counts"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--live", action="store_true", help="使用本地改写组 MPS 权重并严格核对原始输出"
    )
    args = parser.parse_args()
    print("MPS" if args.live else "归档回放", check(args.live))
