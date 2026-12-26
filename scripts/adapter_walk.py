"""Exercise actual offline adapter weights on a fresh temporary store and loopback socket."""

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

from scripts.dataset import read
from scripts.price_pairs import expand


@contextmanager
def temporary_service(device):
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        env = dict(
            os.environ,
            ENGINE="adapter",
            BASE_MODEL="models/base",
            ADAPTER="runs/mps/best",
            DEVICE=device,
            HF_HUB_OFFLINE="1",
            DB_PATH=str(Path(tmp) / "test.db"),
        )
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--fd",
                str(sock.fileno()),
                "--log-level",
                "warning",
            ],
            env=env,
            pass_fds=(sock.fileno(),),
        )
        try:
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError("本地模型服务启动失败，请确认基座与适配器")
                try:
                    with urlopen(url + "/health", timeout=1) as response:
                        assert json.load(response)["engine"] == "adapter"
                        break
                except (URLError, TimeoutError):
                    time.sleep(0.4)
            else:
                raise TimeoutError("本机服务启动超时")
            yield url
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def exercise(url, shots):
    rows = [r for r in expand(read("price_pairs")) if r["id"] in ("P01a", "P03b")]
    assert len(rows) == 2
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        expect(page.locator("#engine")).to_have_text("Qwen2.5 + LoRA")
        click("＋ 新建任务")
        click("批量导入")
        page.fill(
            "#input",
            json.dumps(
                [{"text": r["text"], "category": r["category"]} for r in rows], ensure_ascii=False
            ),
        )
        with page.expect_response(
            lambda r: r.status == 202 and r.url.endswith("/api/jobs")
        ) as submitted:
            click("开始抽取 →")
        job = url + "/api/jobs/" + submitted.value.json()["id"]
        expect(page.locator("#queue")).to_contain_text("2 / 2", timeout=150000)
        result = page.request.get(job).json()["items"]
        assert all(row["model"] == "adapter" and row["raw"] for row in result)
        assert result[0]["report"]["aliases"] == {"售价": "价格"}
        assert page.request.get(job + "/export").status == 409
        expect(page.locator("#review")).to_contain_text("售价 → 价格")
        expect(page.locator('[name="价格"]')).to_have_value("82元")
        click("校验草稿")
        expect(page.locator("#preview-result")).to_contain_text("82.00")
        shots.mkdir(exist_ok=True, parents=True)
        page.screenshot(path=shots / "adapter-alias.png", full_page=True)
        click("确认入库 ✓")
        expect(page.locator("#review .status")).to_have_text("已入库")
        page.set_viewport_size({"width": 390, "height": 844})
        click("任务记录")
        page.fill("#job-query", "青野水壶")
        click("查询")
        expect(page.locator("#job-page")).to_contain_text("本页 1 批")
        page.locator("#jobs button").first.click()
        expect(page.locator(".entry.selected")).to_contain_text("青野水壶")
        expect(page.locator("#quote mark.conflict")).to_have_text(["125元", "115元"])
        expect(page.locator('[name="价格"]')).to_have_value("")
        assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
        page.once("dialog", lambda d: d.accept("冲突售价需要核实"))
        click("退回")
        expect(page.locator("#review .status")).to_have_text("已退回")
        exported = page.request.get(job + "/export").json()
        assert len(exported) == 1 and exported[0]["价格"] == "82.00"
        assert not errors, errors
        print(
            "PASS adapter / Chrome / P01a alias + approval / P03b conflict + rejection / one exported"
        )
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", default="mps", choices=["mps", "cpu", "cuda"])
    parser.add_argument("--shots", type=Path, default=Path("runs/adapter-walk"))
    args = parser.parse_args()
    with temporary_service(args.device) as url:
        exercise(url, args.shots)
