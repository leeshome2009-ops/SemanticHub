"""Fresh demo only. Run after browser_initialization.py on the dual-service demo."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

url = os.environ["HUB_TEST_URL"]
assert url.startswith("http://127.0.0.1:") and os.environ.get("HUB_E2E_DEMO") == "1"
with sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path="/usr/bin/chromium", args=["--no-sandbox"]
    )
    page = browser.new_page(viewport={"width": 1366, "height": 820})
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def click(text):
        page.get_by_role("button", name=text, exact=True).first.click()

    def shot(name):
        if folder := os.environ.get("HUB_SCREENSHOTS"):
            page.screenshot(path=str(Path(folder) / (name + ".png")))

    def size():
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.locator("main").evaluate("e => e.scrollWidth <= e.clientWidth+1")
        page.set_viewport_size({"width": 1366, "height": 820})

    try:
        page.goto(url + "#extract", wait_until="networkidle")
        click("FRM 示例")
        click("开始解析")
        page.get_by_text("查看组件和字段绑定", exact=True).click()
        expect(page.get_by_text("支付总金额", exact=True).first).to_be_visible()
        expect(page.locator(".frm-evidence")).to_contain_text("均值分析（隐藏）")
        shot("frm")
        size()
        page.goto(url + "#releases/retail.paid")
        click("对账并提交复核")
        page.get_by_text("待复核", exact=True).first.wait_for()
        shot("release")
        size()
        click("复核并生效")
        page.get_by_role("dialog").locator("textarea").fill("合成数据复测")
        click("确认复核并生效")
        click("试查数据")
        click("执行查询")
        expect(page.locator(".rel-result td").last).to_contain_text("180")
        page.keyboard.press("Escape")
        page.goto(url + "#agent/retail.paid")
        click("检索上下文")
        click("确认查询范围")
        click("执行查询")
        expect(page.locator(".rel-result td").last).to_contain_text("100")
        shot("agent-query")
        page.keyboard.press("Escape")
        page.goto(url + "#releases/retail.paid")
        click("立即停用")
        page.get_by_role("dialog").locator("textarea").fill("结束演练")
        click("确认立即停用")
        click("重新对账并申请回退")
        click("确认重新对账并申请回退")
        expect(page.get_by_text("待复核", exact=True).first).to_be_visible()
        assert not errors, errors
        print("FRM, release, Agent query and withdrawal UI OK")
    except Exception:
        shot("release-failure")
        print(errors, page.locator("body").inner_text()[-650:])
        raise
    finally:
        browser.close()
