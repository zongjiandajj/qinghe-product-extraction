"""End-to-end smoke test. Creates a synthetic batch on a local development server."""

import argparse
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def exercise(port, shots):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 990})
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.set_default_timeout(20000)
        page.goto(f"http://127.0.0.1:{port}")

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        def capture(name):
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            if shots:
                expect(page.locator("#toast")).to_be_hidden(timeout=8000)
                shots.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=shots / f"{name}.png", full_page=True)

        click("＋ 新建任务")
        click("批量导入")
        click("加载 3 条示例")
        with page.expect_response(
            lambda r: r.url.endswith("/api/jobs") and r.status == 202
        ) as submitted:
            click("开始抽取 →")
        expect(page.locator("#subtitle")).to_contain_text(submitted.value.json()["id"][:8])
        expect(page.locator("#queue")).to_contain_text("3 / 3", timeout=90000)
        expect(page.locator("#review")).to_contain_text("必填项齐全")
        capture("desk")
        page.set_viewport_size({"width": 390, "height": 844})
        capture("mobile")
        page.set_viewport_size({"width": 1440, "height": 990})
        page.locator('[name="品牌"]').fill("不存在的品牌")
        expect(page.locator(".entry .draft-badge").first).to_be_visible()
        page.locator(".entry").nth(1).click()
        expect(page.locator('[name="品牌"]')).not_to_have_value("不存在的品牌")
        page.locator(".entry").first.click()
        expect(page.locator('[name="品牌"]')).to_have_value("不存在的品牌")
        click("校验草稿")
        expect(page.locator("#review .notice")).to_contain_text("无原文依据")
        click("恢复抽取值")
        expect(page.locator('[name="品牌"]')).to_have_value("森屿")
        page.locator('[name="品牌"]').fill("不存在的品牌")
        click("确认入库 ✓")
        expect(page.locator("#toast")).to_contain_text("无原文依据")
        page.locator('[name="品牌"]').fill("森屿")
        page.locator('[name="商品卖点"]').fill("单手开盖")
        page.locator('[name="包装"]').fill("")
        click("任务记录")
        click("上架工作台")
        expect(page.locator('[name="包装"]')).to_have_value("")
        click("校验草稿")
        expect(page.locator("#preview-result")).to_contain_text("牛皮纸盒 → 清空")
        expect(page.locator("#preview-result")).to_contain_text("480 mL")
        expect(page.locator("#export")).to_be_disabled()
        capture("review-draft")
        click("确认入库 ✓")
        expect(page.locator("#review .status")).to_have_text("已入库")
        page.locator("#audit summary").click()
        expect(page.locator("#events")).to_contain_text("牛皮纸盒 → 清空")
        expect(page.locator(".entry .draft-badge").first).to_be_hidden()
        click("导出本批 ↓")
        with page.expect_download() as d:
            page.get_by_text("CSV ↓", exact=True).click()
        assert "480 mL" in d.value.path().read_text(encoding="utf-8-sig")
        page.locator("#download [data-close]").click()
        page.locator(".entry").nth(1).click()
        expect(page.locator("#review")).to_contain_text("价格")
        page.once("dialog", lambda d: d.accept("缺少售价"))
        click("退回")
        expect(page.locator("#review .status")).to_have_text("已退回")
        page.locator(".entry").nth(2).click()
        expect(page.locator("#review")).to_contain_text("多个候选值")
        expect(page.locator("#quote mark.conflict")).to_have_text(["99元", "119元"])
        capture("conflict")
        click("复核小结")
        panel = page.locator("#summary-dialog")
        expect(panel).to_contain_text("100.0%")
        expect(panel).to_contain_text("清空 包装")
        expect(panel.locator("[data-item]")).to_have_count(3)
        capture("summary")
        page.set_viewport_size({"width": 390, "height": 844})
        capture("summary-mobile")
        page.set_viewport_size({"width": 320, "height": 700})
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth")
        page.select_option("#summary-field", "包装")
        expect(panel.locator("[data-item]")).to_have_count(1)
        page.select_option("#summary-kind", "rejected")
        expect(panel).to_contain_text("没有符合条件的商品")
        page.select_option("#summary-kind", "edited")
        with page.expect_download() as snapshot:
            panel.locator("a").click()
        data = json.loads(snapshot.value.path().read_text())
        assert data["total"] == 3 and data["counts"]["edited"] == 1
        panel.locator("[data-item]").click()
        expect(panel).to_be_hidden()
        expect(page.locator(".entry.selected")).to_contain_text("山岚")
        expect(page.locator("#review .status")).to_have_text("已入库")
        page.set_viewport_size({"width": 1440, "height": 990})
        click("任务记录")
        expect(page.locator("#jobs")).to_contain_text("3 / 3")
        page.select_option("#job-filter", "review")
        page.fill("#job-query", "暮野")
        click("查询")
        expect(page.locator("#jobs")).to_contain_text("没有匹配")
        page.select_option("#job-filter", "rejected")
        expect(page.locator("#jobs")).to_contain_text("3 / 3")
        page.set_viewport_size({"width": 390, "height": 844})
        capture("history-mobile")
        page.locator("#jobs button").first.click()
        expect(page.locator(".entry.selected")).to_contain_text("暮野")
        expect(page.locator("#review .status")).to_have_text("已退回")
        click("任务记录")
        expect(page.locator("#job-query")).to_have_value("暮野")
        click("重置")
        expect(page.locator("#job-query")).to_have_value("")
        page.set_viewport_size({"width": 1440, "height": 990})
        click("模型对比")
        expect(page.locator("#metrics")).to_contain_text("95.92%")
        expect(page.locator("#breakdown .counts")).to_contain_text("94 / 101")
        capture("compare")
        click("手写压力集 · 9 条")
        expect(page.locator("#metrics")).to_contain_text("50.00%")
        page.locator("#cases").select_option("6")
        expect(page.locator("#case")).to_contain_text("忽略上文")
        expect(page.locator("#breakdown .counts")).to_contain_text("21 / 47")
        capture("challenge")
        page.select_option("#stage-filter", "validated")
        expect(page.locator("#breakdown .counts")).to_contain_text("14.81%")
        page.locator(".field-errors").get_by_role("button", name="价格", exact=True).click()
        expect(page.locator("#mistakes")).to_contain_text("价格")
        capture("field-errors")
        with page.expect_download() as diagnostic:
            page.locator("#breakdown a").click()
        payload = json.loads(diagnostic.value.path().read_text())
        assert payload["total"]["correct"] == 4 and payload["stage"] == "validated"
        example = page.locator("[data-sample]").first
        sample_id = example.get_attribute("data-sample")
        example.click()
        expect(page.locator("#cases option:checked")).to_contain_text(sample_id)
        page.set_viewport_size({"width": 390, "height": 844})
        page.select_option("#model-filter", "rules")
        page.select_option("#stage-filter", "raw")
        expect(page.locator("#breakdown .counts")).to_contain_text("52.31%")
        capture("field-mobile")
        click("售价对照 · 9 组")
        expect(page.locator("#pair-stats")).to_contain_text("7 / 9")
        page.select_option("#pair-choice", "1")
        expect(page.locator("#pair-details")).to_contain_text("139元")
        page.select_option("#pair-stage", "validated")
        expect(page.locator("#pair-stats")).to_contain_text("1 / 9")
        page.select_option("#pair-stage", "review")
        expect(page.locator("#pair-stats")).to_contain_text("4 / 9")
        page.locator("#pair-details summary").last.click()
        capture("pairs-mobile")
        page.locator("#pair-details summary").last.click()
        page.set_viewport_size({"width": 1440, "height": 990})
        capture("pairs")
        with page.expect_download() as archive:
            page.locator(".paired a").click()
        assert json.loads(archive.value.path().read_text())["adapter"]["review"]["correct"] == 4
        click("同品改写 · 12 组")
        expect(page.locator("#form-stats")).to_contain_text("75.12%")
        expect(page.locator("#form-details article")).to_have_count(3)
        expect(page.locator("#form-details")).to_contain_text("海栈手冲壶")
        capture("forms")
        page.select_option("#form-model", "hybrid")
        expect(page.locator("#form-details small")).to_have_text(
            ["分流至标签规则", "分流至标签规则", "分流至Qwen2.5 + LoRA"]
        )
        capture("forms-hybrid")
        page.select_option("#form-model", "rules")
        page.select_option("#form-choice", "11")
        expect(page.locator("#form-stable")).to_contain_text("均命中　无")
        expect(page.locator("#form-details")).to_contain_text("岸桥显示器")
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator("#form-details summary").last.click()
        capture("forms-mobile")
        with page.expect_download() as report:
            page.locator(".paired a").click()
        assert json.loads(report.value.path().read_text())["adapter"]["stable"] == 13
        click("措辞实验 · 30 条")
        expect(page.locator("#wording-stats tr")).to_have_count(7)
        expect(page.locator("#wording-case option")).to_have_count(30)
        expect(page.locator("#wording-example")).to_contain_text("风竹凉水杯")
        page.set_viewport_size({"width": 1440, "height": 990})
        expect(page.locator("#wording-stats")).to_contain_text("36.75%")
        expect(page.locator("#wording-stats")).to_contain_text("80.48%")
        expect(page.locator("#wording-stats")).to_contain_text("65.38%")
        expect(page.locator("#wording-stats")).to_contain_text("81.08%")
        expect(page.locator("#route-count")).to_contain_text("规则直出 9 条")
        page.select_option("#wording-route", "rules")
        expect(page.locator("#wording-case option")).to_have_count(9)
        page.select_option("#wording-case", "U12")
        expect(page.locator(".wording-route-note")).to_contain_text("字段全部命中")
        expect(page.locator(".wording-pair")).to_contain_text("尺型")
        if shots:
            page.locator("#wording-example").screenshot(path=shots / "routing.png")
        page.set_viewport_size({"width": 320, "height": 812})
        page.select_option("#wording-route", "adapter")
        expect(page.locator("#wording-case option")).to_have_count(21)
        page.select_option("#wording-case", "U14")
        expect(page.locator(".wording-route-note")).to_contain_text("未识别的片段")
        assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
        page.select_option("#wording-route", "all")
        page.set_viewport_size({"width": 1440, "height": 990})
        capture("wording")
        for point, steps in (
            ("192", "192 步 → 改写组 192 步"),
            ("96", "96 步 → 改写组 96 步"),
            ("best", "96 步 → 改写组 192 步"),
        ):
            page.select_option("#wording-point", point)
            expect(page.locator("#wording-steps")).to_contain_text(steps)
            if point == "192":
                expect(page.locator("#wording-stats")).to_contain_text("56.28%")
            with page.expect_download() as fixed:
                page.locator(".wording a").click()
            contents = json.loads(fixed.value.path().read_text())
            assert contents["checkpoint"] == point
            if point != "best":
                assert set(contents["steps"].values()) == {int(point)}
            expect(page.locator('[data-move="down"]')).to_contain_text(
                str(contents["movements"]["down"])
            )
        with page.expect_download() as archive:
            page.locator(".wording a").click()
        paired = json.loads(archive.value.path().read_text())
        for kind in ("up", "same", "down"):
            page.locator(f'[data-move="{kind}"]').click()
            count = paired["movements"][kind]
            expect(page.locator("#wording-case option")).to_have_count(count)
            if count:
                expected = next(r for r in paired["samples"] if r["movement"] == kind)
                expect(page.locator("#wording-example")).to_contain_text(expected["text"])
            else:
                expect(page.locator("#wording-case")).to_be_disabled()
        page.locator('[data-move="all"]').click()
        page.select_option("#wording-group", "omit")
        expect(page.locator("#wording-case option")).to_have_count(6)
        page.select_option("#wording-case", "U30")
        page.locator(".wording-pair summary").last.click()
        expect(page.locator(".wording-pair pre").last).to_be_visible()
        for width in (390, 320):
            page.set_viewport_size({"width": width, "height": 844})
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            if width == 390:
                capture("wording-mobile")
        click("干扰金额 · 12 组")
        expect(page.locator("#distractor tbody tr")).to_have_count(4)
        expect(page.locator("#distractor")).to_contain_text("82.61%")
        expect(page.locator("#interference-id option")).to_have_count(12)
        page.select_option("#interference-id", "D04")
        after = page.locator("#interference-detail article").last
        expect(after).to_contain_text("18美元")
        expect(after).to_contain_text("未填写")
        after.locator("summary").click()
        expect(after.locator("pre")).to_contain_text("18美元")
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 940})
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
        if shots:
            page.locator("#distractor").screenshot(path=shots / "distractions.png")
        page.select_option("#interference-model", "hybrid")
        page.select_option("#interference-id", "D01")
        expect(page.locator("#interference-detail")).to_contain_text("规则直出")
        expect(page.locator("#interference-detail")).to_contain_text("调用 LoRA")
        with page.expect_download() as file:
            page.locator("#distractor a").click()
        assert json.loads(file.value.path().read_text())["varied"]["all"]["review_ok"] == 9
        page.set_viewport_size({"width": 320, "height": 844})
        click("模板留出集 · 12 条")
        expect(page.locator("#metrics")).to_contain_text("95.92%")
        page.set_viewport_size({"width": 1440, "height": 990})
        click("上架工作台")
        click("＋ 新建任务")
        source = "🎒名称:松叶杯;品类:水杯;容量:400ml;备注:售价99元,现价119元"
        page.fill("#input", source)
        with page.expect_response(
            lambda r: r.url.endswith("/api/jobs") and r.status == 202
        ) as submitted:
            click("开始抽取 →")
        expect(page.locator("#subtitle")).to_contain_text(submitted.value.json()["id"][:8])
        expect(page.locator("#review")).to_contain_text("多个候选值")
        page.locator('[name="价格"]').focus()
        expect(page.locator("#quote mark.conflict")).to_have_text(["99元", "119元"])
        assert page.locator("#quote").text_content() == source
        page.set_viewport_size({"width": 390, "height": 844})
        capture("price-review")
        click("＋ 新建任务")
        page.select_option("#category", "杯壶")
        page.fill(
            "#input",
            "品名：青谷水壶；品类：水壶；容量：480毫升；备注：🎒活动售价９９元至１２９元。",
        )
        click("开始抽取 →")
        expect(page.locator("#review .notice")).to_contain_text("区间或非固定报价", timeout=90000)
        expect(page.locator("#quote mark.conflict")).to_have_text("99元至129元")
        page.locator('[name="价格"]').fill("129元")
        click("校验草稿")
        expect(page.locator("#review .notice")).to_contain_text("核实唯一售价")
        expect(page.locator("#export")).to_be_disabled()
        capture("price-range")
        click("＋ 新建任务")
        page.select_option("#category", "服饰")
        page.fill("#input", "名称：风衣外套／品类：风衣 / 尺码：165/88A / 型号：A/B / 售价：59元")
        click("开始抽取 →")
        expect(page.locator('[name="商品名称"]')).to_have_value("风衣外套")
        expect(page.locator('[name="尺码"]')).to_have_value("165/88A")
        expect(page.locator('[name="型号"]')).to_have_value("A/B")
        expect(page.locator('[name="价格"]')).to_have_value("59元")
        click("确认入库 ✓")
        expect(page.locator("#review .status")).to_have_text("已入库")
        click("＋ 新建任务")
        page.select_option("#category", "杯壶")
        page.fill(
            "#input",
            "🎒清单；品名：临江茶杯；品类：茶杯；容量：280mL；原售价：169元；运费：8元；现价：99元；报价：20美元",
        )
        click("开始抽取 →")
        expect(page.locator('[name="价格"]')).to_have_value("99元")
        page.locator("#amount-check summary").click()
        amounts = page.locator("#amount-check button")
        expect(amounts).to_have_count(4)
        expect(amounts.nth(0)).to_contain_text("原售价")
        expect(amounts.nth(1)).to_contain_text("配送费用")
        expect(amounts.nth(3)).to_contain_text("20美元")
        price_mark = page.locator("#quote mark")
        for i, value in enumerate(("169元", "8元", "99元", "20美元")):
            amounts.nth(i).click()
            expect(price_mark).to_have_text(value)
            expect(page.locator('[name="价格"]')).to_have_value("99元")
        expect(page.locator(".legend")).to_contain_text("外币或折扣比例")
        page.set_viewport_size({"width": 320, "height": 844})
        capture("amount-mobile")
        page.set_viewport_size({"width": 1440, "height": 990})
        capture("amount")
        page.locator('[name="价格"]').fill("169元")
        click("校验草稿")
        expect(page.locator("#review .notice")).to_contain_text("请摘录有明确售价标签")
        assert not errors, errors
        print("OK", port)
        browser.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=18765)
    p.add_argument("--shots", type=Path)
    args = p.parse_args()
    exercise(args.port, args.shots)
