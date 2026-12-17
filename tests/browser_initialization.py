"""Run only on a fresh isolated demo, after building ui."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

url = os.environ.get("HUB_TEST_URL", "http://127.0.0.1:3039/")
assert url.startswith("http://127.0.0.1:") and os.environ.get("HUB_E2E_DEMO") == "1"
with sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path="/usr/bin/chromium", args=["--no-sandbox"]
    )
    page = browser.new_page(viewport={"width": 1366, "height": 820})
    page.set_default_timeout(3700)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def shoot(name):
        if folder := os.environ.get("HUB_SCREENSHOTS"):
            page.screenshot(path=str(Path(folder) / (name + ".png")))

    def click(text):
        page.get_by_role("button", name=text).first.click()

    try:
        page.goto(url + "#init", wait_until="networkidle")
        expect(page.get_by_text("演示环境", exact=True).first).to_be_visible()
        shoot("init")
        page.set_viewport_size({"width": 390, "height": 844})
        shoot("mobile")
        assert page.locator("main").evaluate("e => e.scrollWidth <= e.clientWidth+1")
        click("加载零售示例")
        click("模型配置")
        expect(page.locator("input[type=password]")).to_be_disabled()
        page.set_viewport_size({"width": 1366, "height": 820})
        click("使用规则继续")
        click("维度 · 2")
        page.locator("summary").filter(has_text="维度值与权限").first.click()
        expect(page.get_by_label("标准编码").first).to_have_value("APP")
        page.get_by_label("分析师", exact=True).first.uncheck()
        page.get_by_label("分析师", exact=True).first.check()
        page.locator("summary").filter(has_text="维度值与权限").first.click()
        shoot("dimensions")
        click("业务知识 · 1")
        expect(page.get_by_label("文档名称")).to_have_value("零售业务口径手册")
        click("预览变更")
        page.locator(".init-scroll").wait_for()
        shoot("preview")
        click("提交审核")
        click("审核并发布")
        click("验证 Agent 上下文")
        click("检索上下文")
        expect(page.get_by_text("东区 → 华东 · EAST")).to_be_visible()
        expect(page.get_by_text("手机端 → 移动端 · APP")).to_be_visible()
        shoot("evidence")
        page.goto(url + "#init")
        click("加载零售示例")
        click("使用规则继续")
        click("预览变更")
        expect(page.get_by_role("button", name="全部已是最新版本")).to_be_disabled()
        assert not errors, errors
        print("initialization UI OK")
    except Exception:
        shoot("failure")
        print(errors, page.locator("body").inner_text()[-650:])
        raise
    finally:
        browser.close()
