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
        before = page.request.get(f"http://127.0.0.1:{port}/api/jobs").json()
        duplicated = '{"category":"服饰","text":"衬衫","text":"风衣"}'
        lines = [
            '{"category":"杯壶","text":"保温杯"}',
            "",
            duplicated,
            '{"category":"文具","text":"笔"}',
        ]
        page.set_input_files(
            "#file",
            {
                "name": "商品清单.jsonl",
                "mimeType": "application/json",
                "buffer": "\n".join(lines).encode(),
            },
        )
        expect(page.locator("#input")).to_have_value("\n".join(lines))
        click("开始抽取 →")
        result = page.locator("#import-result")
        expect(result).to_contain_text("存在重复字段")
        expect(result.locator("button")).to_have_text(["第 3 行", "第 4 行"])
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 990})
            assert page.locator("#create").evaluate("d=>d.scrollWidth<=d.clientWidth")
        if shots:
            shots.mkdir(parents=True, exist_ok=True)
            page.locator("#create").screenshot(path=shots / "import-check.png")
        click("第 3 行")
        assert (
            page.locator("#input").evaluate("e=>e.value.slice(e.selectionStart,e.selectionEnd)")
            == duplicated
        )
        page.fill("#input", "[" + duplicated + "]")
        expect(result).to_be_hidden()
        click("检查格式")
        expect(result).to_contain_text("第 1 条")
        click("加载 3 条示例")
        expect(result).to_be_hidden()
        click("检查格式")
        expect(result).to_contain_text("3 条通过格式检查")
        assert page.request.get(f"http://127.0.0.1:{port}/api/jobs").json() == before
        with page.expect_response(
            lambda r: r.url.endswith("/api/jobs") and r.status == 202
        ) as submitted:
            click("开始抽取 →")
        expect(page.locator("#subtitle")).to_contain_text(submitted.value.json()["id"][:8])
        expect(page.locator("#queue")).to_contain_text("3 / 3", timeout=90000)
        expect(page.locator("#review")).to_contain_text("必填项齐全")
        click("复核小结")
        panel = page.locator("#summary-dialog")
        expect(panel.locator("[data-step]")).to_have_count(3)
        for width in (1440, 390, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert panel.evaluate("el=>el.scrollWidth<=el.clientWidth")
            if shots and width != 320:
                panel.screenshot(path=shots / f"pending-{width}.png")
        for key, category in (("conflict", "数码"), ("missing", "服饰"), ("confirm", "杯壶")):
            chip = panel.locator(f'[data-step="{key}"]')
            chip.click()
            expect(chip).to_have_attribute("aria-pressed", "true")
            expect(panel.locator("[data-item]")).to_have_count(1)
            expect(panel.locator("[data-item]")).to_contain_text(category)
        panel.locator('[data-step="confirm"]').click()
        expect(panel.locator("[data-item]")).to_have_count(3)
        panel.locator('[data-step="confirm"]').click()
        panel.locator("[data-item]").click()
        expect(panel).to_be_hidden()
        expect(page.locator('[name="品牌"]')).to_have_value("森屿")
        page.set_viewport_size({"width": 1440, "height": 990})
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
        click("核对补交与整批导出 →")
        expect(panel).to_contain_text("还有 2 件未入库")
        expect(panel.locator("a")).to_have_count(0)
        panel.locator("[data-close]").click()
        click("复核小结")
        expect(panel.locator("h2")).to_have_text("复核小结")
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
        click("字段顺序 · 4 组")
        expect(page.locator("#order-groups button")).to_have_count(4)
        expect(page.locator("#order-case option")).to_have_count(30)
        expect(page.locator("#order-stats")).to_contain_text("80.48%")
        with page.expect_download() as order_file:
            page.locator("#order-trial a").click()
        results = json.loads(order_file.value.path().read_text())
        for split, result in results["groups"].items():
            page.locator(f'#order-groups [data-split="{split}"]').click()
            expect(page.locator("#order-case option")).to_have_count(result["size"])
            for move, count in result["movements"].items():
                page.select_option("#order-move", move)
                expect(page.locator("#order-case option")).to_have_count(count)
                if count:
                    expect(page.locator("#order-example article")).to_have_count(2)
                else:
                    expect(page.locator("#order-case")).to_be_disabled()
        page.locator('#order-groups [data-split="challenge"]').click()
        page.select_option("#order-move", "down")
        page.select_option("#order-case", "C01")
        case = page.locator("#order-example article").last
        expect(case).to_contain_text("无法解析为有效对象")
        for side in page.locator("#order-example article").all():
            side.locator("summary").click()
            expect(side.locator("pre")).to_be_visible()
        assert case.locator("pre").inner_text().count('"价格"') == 2
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 960})
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
        if shots:
            page.locator("#order-trial").screenshot(path=shots / "target-order.png")
        page.set_viewport_size({"width": 320, "height": 844})
        click("报价顺序 · 12 组")
        expect(page.locator("#quote-group")).to_have_value("Q04")
        expect(page.locator("#quote-cases article")).to_have_count(3)
        expect(page.locator("#quote-cases article").first).to_contain_text("待人工确认")
        expect(page.locator("#quote-cases article").last).to_contain_text("不具备入库条件")
        for name in ("rules", "varied", "mention", "current"):
            page.locator(f'#quote-methods button[data-method="{name}"]').click()
            expect(page.locator("#quote-group")).to_have_value("Q04")
            expect(page.locator("#quote-ready")).to_contain_text("0 / 12 条")
            if name == "rules":
                expect(page.locator("#quote-cases article").first).to_contain_text("不具备入库条件")
        page.locator("#quote-cases summary").nth(1).click()
        expect(page.locator("#quote-cases pre").nth(1)).to_contain_text("129元")
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 910})
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            if shots and width == 1440:
                page.locator("#quote-order-panel").screenshot(path=shots / "quote-order.png")
        page.select_option("#quote-group", "Q12")
        expect(page.locator("#quote-cases")).to_contain_text("云雁拓展坞")
        with page.expect_download() as quote_data:
            page.locator("#quote-order-panel a").click()
        values = json.loads(quote_data.value.path().read_text())
        assert len(values["rows"]) == 36
        page.set_viewport_size({"width": 320, "height": 844})
        click("条件价 · 15 组")
        expect(page.locator("#terms-id option")).to_have_count(15)
        expect(page.locator("#terms-cases article")).to_have_count(4)
        limited = page.locator('#terms-cases [data-side="limited"]')
        paired = page.locator('#terms-cases [data-side="paired"]')
        expect(limited.locator(".terms-stages b")).to_have_text(["误放行", "拦截", "拦截"])
        expect(paired.locator(".terms-stages b")).to_have_text(["拦截", "拦截", "可送审"])
        paired.locator("summary").click()
        expect(paired.locator("pre").last).to_contain_text("105元")
        expect(paired).to_contain_text("分流至标签规则")
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 910})
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            if shots and width in (390, 1440):
                name = "price-terms-mobile" if width == 390 else "price-terms"
                page.locator("#terms-panel").screenshot(path=shots / f"{name}.png")
        page.select_option("#terms-id", "T15")
        page.select_option("#terms-model", "mention")
        expect(page.locator("#terms-id")).to_have_value("T15")
        expect(page.locator("#terms-totals article").nth(1)).to_contain_text("0 / 15")
        click("下一件 →")
        expect(page.locator("#terms-id")).to_have_value("T01")
        page.select_option("#terms-model", "rules")
        expect(page.locator("#terms-totals article")).to_have_count(2)
        expect(paired.locator(".terms-stages b")).to_have_text(["拦截", "可送审"])
        with page.expect_download() as terms_data:
            page.locator("#terms-panel a").click()
        report = json.loads(terms_data.value.path().read_text())
        assert len(report["rows"]) == 60 and len(report["overrides"]) == 30
        page.set_viewport_size({"width": 320, "height": 844})
        click("计价单位 · 12 组")
        expect(page.locator("#terms-id option")).to_have_count(12)
        expect(page.locator("#terms-totals article").first).to_contain_text("6 / 24")
        page.locator("#terms-risk").click()
        expect(page.locator("#terms-id")).to_have_value("UQ02")
        bulk = page.locator('#terms-cases [data-side="bulk"]')
        expect(bulk.locator(".terms-stages b")).to_have_text(["误放行", "拦截", "拦截"])
        expect(bulk.locator("mark")).to_contain_text("每公斤")
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 920})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if shots and width != 320:
                page.locator("#terms-panel").screenshot(path=shots / f"units-{width}.png")
        page.select_option("#terms-id", "UQ11")
        single = page.locator('#terms-cases [data-side="unit"]')
        expect(single).to_contain_text("缺少必填字段 · 功率")
        expect(single.locator(".terms-stages b")).to_have_text(["拦截", "拦截", "可送审"])
        page.select_option("#terms-model", "mention")
        expect(single.locator(".terms-stages b")).to_have_text(["拦截", "可送审", "可送审"])
        expect(page.locator("#terms-totals article").first).to_contain_text("5 / 24")
        page.select_option("#terms-model", "rules")
        expect(page.locator("#terms-risk")).to_be_disabled()
        with page.expect_download() as unit_data:
            page.locator("#terms-panel a").click()
        report = json.loads(unit_data.value.path().read_text())
        assert len(report["rows"]) == 48 and len(report["overrides"]) == 12
        page.set_viewport_size({"width": 320, "height": 844})
        click("包装与包邮 · 12 组")
        expect(page.locator("#packing-id option")).to_have_count(12)
        expect(page.locator("#packing-result [data-mode]")).to_have_count(4)
        wrong = page.locator('#packing-result [data-mode="pack"]')
        expect(wrong).to_contain_text("需处理")
        wrong.locator("summary").click()
        expect(wrong.locator("pre")).to_contain_text("12W")
        expect(wrong).to_contain_text("仅含容量或功率")
        page.select_option("#packing-arm", "varied_hybrid")
        expect(page.locator(".pack-summary")).to_contain_text("40 / 48")
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 930})
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            if shots and width in (390, 1440):
                name = "packing-mobile" if width == 390 else "packing"
                page.locator("#packing-panel").screenshot(path=shots / f"{name}.png")
        page.select_option("#packing-arm", "mention")
        expect(wrong).to_contain_text("有差异仍可送审")
        page.locator("#packing-next").click()
        expect(page.locator("#packing-id")).not_to_have_value("P11")
        page.select_option("#packing-arm", "rules")
        page.select_option("#packing-id", "P01")
        expect(wrong).to_contain_text("正确且可送审")
        with page.expect_download() as packing_data:
            page.locator("#packing-panel a").click()
        packing = json.loads(packing_data.value.path().read_text())
        assert len(packing["rows"]) == 48 and len(packing["arms"]) == 5
        page.set_viewport_size({"width": 320, "height": 844})
        click("规格缺失 · 12 组")
        expect(page.locator("#spec-id option")).to_have_count(12)
        expect(page.locator("#spec-result article").first).to_contain_text("误填")
        expect(page.locator("#spec-result article").first).to_contain_text("18瓦")
        expect(page.locator("#spec-result mark")).to_contain_text("9瓦")
        page.select_option("#spec-filter", "fixed")
        expect(page.locator("#spec-id option")).to_have_count(2)
        page.locator("#spec-result summary").first.click()
        expect(page.locator("#spec-result pre").first).to_contain_text("18瓦")
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 940})
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            if shots:
                page.locator("#spec-panel").screenshot(path=shots / f"spec-{width}.png")
        page.click('#spec-arms [data-arm="rules"]')
        expect(page.locator("#spec-id")).to_be_disabled()
        expect(page.locator("#spec-result")).to_contain_text("没有符合")
        page.click('#spec-arms [data-arm="varied"]')
        expect(page.locator("#spec-id")).to_have_value("S02")
        page.select_option("#spec-filter", "failed")
        page.select_option("#spec-id", "W01")
        expect(page.locator("#spec-result")).to_contain_text("契约无效")
        expect(page.locator("#spec-result")).to_contain_text("未定义字段")
        page.select_option("#spec-filter", "invalid")
        page.click('#spec-arms [data-arm="mention"]')
        expect(page.locator("#spec-id option")).to_have_count(4)
        page.select_option("#spec-id", "W01")
        expect(page.locator("#spec-result")).to_contain_text("容量不属于数码类目")
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 940})
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            if shots and width == 390:
                page.locator("#spec-panel").screenshot(path=shots / "contract-mobile.png")
        with page.expect_download() as spec_file:
            page.locator("#spec-panel a").click()
        assert len(json.loads(spec_file.value.path().read_text())["groups"]) == 12
        page.set_viewport_size({"width": 320, "height": 844})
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
        page.select_option("#category", "杯壶")
        page.fill("#input", "商品名称：竹影壶；品类：水壶；容量：560ml；🎁满2件现价：85元")
        click("开始抽取 →")
        expect(page.locator("#review .notice")).to_contain_text("普通单件售价", timeout=90000)
        page.locator("#amount-check summary").click()
        page.locator("#amount-check button").first.click()
        expect(page.locator("#quote mark")).to_have_text("85元")
        expect(page.locator("#amount-check")).to_contain_text("条件价")
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator('[name="价格"]').fill("85元")
        click("校验草稿")
        expect(page.locator("#review .notice")).to_contain_text("请补充普通单件售价")
        expect(page.locator("#export")).to_be_disabled()
        click("＋ 新建任务")
        page.select_option("#category", "杯壶")
        page.fill(
            "#input",
            "商品名称：霁月旅行杯；品类：旅行杯；容量：510ml；🎁售价：７６元。此价仅限会员",
        )
        click("开始抽取 →")
        expect(page.locator("#review .notice")).to_contain_text("普通单件售价", timeout=90000)
        page.locator("#amount-check summary").click()
        page.locator("#amount-check button").first.click()
        expect(page.locator("#amount-check")).to_contain_text("此价仅限会员")
        expect(page.locator("#quote mark")).to_have_text(["76元", "此价仅限会员"])
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 920})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if shots and width == 1440:
                page.locator("#quote").scroll_into_view_if_needed()
                page.screenshot(path=shots / "price-scope.png")
        page.locator("#amount-check button").first.click()
        expect(page.locator("#quote")).to_contain_text("🎁售价:76元。此价仅限会员")
        page.locator('[name="价格"]').fill("76元")
        click("校验草稿")
        expect(page.locator("#review .notice")).to_contain_text("普通单件售价")
        expect(page.locator("#export")).to_be_disabled()
        click("＋ 新建任务")
        page.select_option("#category", "杯壶")
        page.fill(
            "#input", "商品名称：霁月保温杯；品类：保温杯；容量：410ml；🎁售价：８９元／件，2件起订"
        )
        click("开始抽取 →")
        expect(page.locator("#review .notice")).to_contain_text("起购数量", timeout=90000)
        page.locator("#amount-check summary").click()
        page.locator("#amount-check button").first.click()
        expect(page.locator("#amount-check")).to_contain_text("89元/件")
        expect(page.locator("#quote mark")).to_have_text(["89元", "2件起订"])
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 920})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if shots and width != 320:
                page.locator("#quote").scroll_into_view_if_needed()
                page.screenshot(path=shots / f"unit-{width}.png")
        page.set_viewport_size({"width": 390, "height": 844})
        click("＋ 新建任务")
        page.select_option("#category", "杯壶")
        page.fill(
            "#input",
            "品名：松雨水杯；品类：水杯；容量：480ml；售价：129元；备注：🎒现价１１９元已作废吗？",
        )
        click("开始抽取 →")
        expect(page.locator("#review .notice")).to_contain_text("报价状态尚未确认", timeout=90000)
        for width in (320, 390, 1400):
            page.set_viewport_size({"width": width, "height": 860})
            expect(page.locator("#quote mark.conflict")).to_have_text(["129元", "119元"])
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator('[name="价格"]').fill("129元")
        click("校验草稿")
        expect(page.locator("#review .notice")).to_contain_text("请核实唯一售价")
        expect(page.locator("#export")).to_be_disabled()
        page.set_viewport_size({"width": 390, "height": 844})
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
        page.once("dialog", lambda d: d.accept("商家反馈需核对现价 <保留原文>"))
        click("退回")
        click("补交供应商资料")
        expect(page.locator("#correct-reason")).to_contain_text("<保留原文>")
        original = page.input_value("#correct-text")
        click("补交并重新抽取")
        expect(page.locator("#correct-error")).to_contain_text("资料未变化")
        page.fill("#correct-text", original.replace("99元", "109元"))
        page.set_viewport_size({"width": 320, "height": 820})
        assert page.locator("#correction").evaluate("d=>d.scrollWidth<=d.clientWidth")
        click("补交并重新抽取")
        expect(page.locator("#review .status")).to_have_text("待复核")
        expect(page.locator('[name="价格"]')).to_have_value("109元")
        expect(page.locator("#export")).to_be_disabled()
        page.locator(".revision summary").click()
        expect(page.locator(".revision del")).to_have_text("99")
        expect(page.locator(".revision ins")).to_have_text("109")
        expect(page.locator(".revision")).to_contain_text("<保留原文>")
        assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
        page.set_viewport_size({"width": 390, "height": 844})
        if shots:
            expect(page.locator("#toast")).to_be_hidden(timeout=8000)
            page.locator("#source").screenshot(path=shots / "correction.png")
        page.set_viewport_size({"width": 1440, "height": 990})
        click("确认入库 ✓")
        expect(page.locator("#review .status")).to_have_text("已入库")
        click("返回原批次")
        expect(page.locator(".revision")).to_contain_text("已补交 · 已入库")
        expect(page.locator("#review .status")).to_have_text("已退回")
        expect(page.locator("#export")).to_be_disabled()
        click("复核小结")
        click("核对补交与整批导出 →")
        expect(panel).to_contain_text("已入库 1 / 1 件")
        expect(panel.locator("[data-item]")).to_be_focused()
        expect(panel).to_contain_text("补交 1 次")
        capture("resolved")
        for width in (390, 320):
            page.set_viewport_size({"width": width, "height": 820})
            assert panel.evaluate("el=>el.scrollWidth<=el.clientWidth")
            if shots:
                panel.screenshot(path=shots / f"resolved-{width}.png")
        with page.expect_download() as completed:
            panel.get_by_text("JSON ↓", exact=True).click()
        product = json.loads(completed.value.path().read_text())[0]
        assert product["价格"] == "109.00" and product["原条目"] != product["id"]
        with page.expect_download() as receipt:
            panel.get_by_text("下载入库证据 JSON ↓", exact=True).click()
        (item,) = json.loads(receipt.value.path().read_text())["items"]
        assert item["values"]["价格"] == product["价格"]
        assert item["revisions"][0]["id"] == product["原条目"]
        assert item["original"] == product["原条目"] and item["id"] == product["id"]
        price = item["evidence"]["价格"]
        assert item["source"][price["start"] : price["end"]] == "109元"
        panel.locator("[data-item]").click()
        expect(panel).to_be_hidden()
        expect(page.locator("#review .status")).to_have_text("已入库")
        click("返回原批次")
        click("查看补交批次")
        expect(page.locator("#review .status")).to_have_text("已入库")
        expect(page.locator("#export")).to_be_enabled()
        click("＋ 新建任务")
        page.select_option("#category", "数码")
        page.fill(
            "#input",
            "🔋品名清单；品名：青岚电源；品类：电源；功率：６５Ｗ；电池能量：88Wh；售价：99元；另一接口输出20W",
        )
        click("开始抽取 →")
        expect(page.locator("#review .notice")).to_contain_text("功率 · 多个候选值")
        expect(page.locator('[name="功率"]')).to_have_value("")
        for width in (1440, 390, 320):
            page.set_viewport_size({"width": width, "height": 860})
            expect(page.locator("#quote mark.conflict")).to_have_text(["65W", "20W"])
            expect(page.locator(".legend")).to_contain_text("核实唯一规格")
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            if shots:
                expect(page.locator("#toast")).to_be_hidden(timeout=8000)
                page.locator("#source").screenshot(path=shots / f"power-{width}.png")
        page.fill('[name="功率"]', "65W")
        click("校验草稿")
        expect(page.locator("#preview-result")).to_be_visible()
        expect(page.locator("#review .notice")).to_contain_text("多个候选值")
        expect(page.locator("#export")).to_be_disabled()
        click("＋ 新建任务")
        page.select_option("#category", "服饰")
        page.fill(
            "#input", "🧥商品名称：松风薄外套；品类：外套；尺码：Ｍ；另有尺码：Ｌ；售价：156元"
        )
        click("开始抽取 →")
        expect(page.locator("#review .notice")).to_contain_text("尺码 · 多个候选值")
        expect(page.locator('[name="尺码"]')).to_have_value("")
        for width in (1440, 390, 320):
            page.set_viewport_size({"width": width, "height": 860})
            expect(page.locator("#quote mark.conflict")).to_have_text(["M", "L"])
            expect(page.locator(".legend")).to_contain_text("每个尺码单独提交")
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            if shots and width != 320:
                page.locator("#source").screenshot(path=shots / f"sizes-{width}.png")
        page.fill('[name="尺码"]', "M")
        click("校验草稿")
        expect(page.locator("#preview-result")).to_be_visible()
        expect(page.locator("#review .notice")).to_contain_text("多个候选值")
        expect(page.locator("#export")).to_be_disabled()
        click("＋ 新建任务")
        page.select_option("#category", "服饰")
        page.fill(
            "#input", "商品名称：山谷短衫；品类：短衫；尺码：Ｌ；颜色：蓝；库存：０件；售价：85元"
        )
        click("开始抽取 →")
        expect(page.locator("#review .notice")).to_contain_text("库存或上架状态待核实")
        expect(page.locator(".legend")).to_contain_text("库存说明")
        for width in (1440, 390, 320):
            page.set_viewport_size({"width": width, "height": 860})
            expect(page.locator("#quote mark.conflict")).to_have_text(["L", "库存:0件"])
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            if shots and width != 320:
                page.locator("#source").screenshot(path=shots / f"stock-{width}.png")
        page.focus('[name="尺码"]')
        expect(page.locator("#quote mark")).to_have_text(["L", "库存:0件"])
        expect(page.locator("#export")).to_be_disabled()
        click("＋ 新建任务")
        page.select_option("#category", "数码")
        page.fill("#input", "澜尾小音箱；品类：音箱；功率：12W；售价：156元")
        click("开始抽取 →")
        expect(page.locator("#quote")).to_contain_text("澜尾小音箱")
        expect(page.locator("#review .notice")).to_contain_text("缺少必填项")
        page.fill('[name="商品名称"]', "小音箱")
        page.fill('[name="品牌"]', "澜尾")
        click("校验草稿")
        panel = page.locator("#name-boundary")
        expect(panel).to_contain_text("澜尾小音箱")
        click("确认入库 ✓")
        expect(page.locator("#name-verified")).to_be_focused()
        expect(page.locator("#export")).to_be_disabled()
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 850})
            assert page.locator("body").evaluate("el=>el.scrollWidth<=innerWidth")
            if shots:
                panel.screenshot(path=shots / f"brand-{width}.png")
        page.check("#name-verified")
        page.fill('[name="商品名称"]', "澜尾小音箱")
        expect(panel).to_be_hidden()
        click("校验草稿")
        expect(page.locator("#name-verified")).not_to_be_checked()
        page.locator("#name-merge").click()
        expect(page.locator('[name="品牌"]')).to_have_value("")
        expect(page.locator('[name="商品名称"]')).to_have_value("澜尾小音箱")
        page.fill('[name="商品名称"]', "小音箱")
        page.fill('[name="品牌"]', "澜尾")
        click("校验草稿")
        page.check("#name-verified")
        click("确认入库 ✓")
        expect(page.locator("#export")).to_be_enabled()
        page.locator("#audit summary").click()
        expect(page.locator("#events")).to_contain_text("已确认品牌与名称")
        click("＋ 新建任务")
        click("批量导入")
        before = page.request.get(f"http://127.0.0.1:{port}/api/jobs").json()
        rows = [
            dict(category="数码", text="台灯💡；功率：１２Ｗ"),
            dict(category="服饰", text="新款外套"),
            dict(category="数码", text="台灯💡;功率:12W"),
            dict(category="服饰", text="新款外套"),
            dict(category="数码", text="台灯💡；功率：16W"),
        ]
        data = "\n\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
        page.fill("#input", data)
        click("开始抽取 →")
        groups = page.locator("#repeated select")
        expect(groups).to_have_count(2)
        expect(page.locator("#repeated")).to_contain_text("规范化后相同")
        expect(page.locator("#repeated")).to_contain_text("原文相同")
        click("第 5 行")
        assert (
            json.loads(
                page.locator("#input").evaluate("e=>e.value.slice(e.selectionStart,e.selectionEnd)")
            )
            == rows[2]
        )
        groups.first.select_option("first")
        click("开始抽取 →")
        expect(page.locator("#import-count")).to_contain_text("还有 1 组待选择")
        assert page.request.get(f"http://127.0.0.1:{port}/api/jobs").json() == before
        page.fill("#input", json.dumps(rows, ensure_ascii=False))
        expect(page.locator("#import-result")).to_be_hidden()
        click("检查格式")
        expect(groups.first).to_have_value("")
        expect(page.locator("#repeated")).to_contain_text("第 3 条")
        page.fill("#input", data)
        click("检查格式")
        groups.first.select_option("first")
        groups.last.select_option("all")
        expect(page.locator("#import-count")).to_contain_text("将提交 4 条")
        expect(page.locator("#input")).to_have_value(data)
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 960})
            for target in ("#create", "#import-result", "#repeated"):
                assert page.locator(target).evaluate("e=>e.scrollWidth<=e.clientWidth"), target
            if shots:
                page.locator("#import-result").screenshot(path=shots / f"duplicates-{width}.png")
        with page.expect_request(
            lambda r: r.url.endswith("/api/jobs") and r.method == "POST"
        ) as sent:
            click("开始抽取 →")
        assert sent.value.post_data_json["items"] == [rows[i] for i in (0, 1, 3, 4)]
        expect(page.locator("#create")).to_be_hidden()
        expect(page.locator("#queue .entry")).to_have_count(4)
        assert not errors, errors
        print("OK", port)
        browser.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=18765)
    p.add_argument("--shots", type=Path)
    args = p.parse_args()
    exercise(args.port, args.shots)
