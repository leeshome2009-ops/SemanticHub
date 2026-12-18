import os
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

url = os.environ.get("HUB_TEST_URL", "http://127.0.0.1:3030/")
assert url.startswith("http://127.0.0.1:") and os.environ.get("HUB_E2E_DEMO") == "1", (
    "Run on a disposable demo database only"
)
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    p = b.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.on(
        "response",
        lambda r: (
            errors.append(str(r.status) + " " + r.url) if r.status >= 400 else None
        ),
    )
    p.set_default_timeout(3900)

    def click(s):
        p.get_by_text(s, exact=True).first.click()

    def shot(s):
        if path := os.environ.get("HUB_SCREENSHOTS"):
            p.screenshot(path=str(Path(path) / (s + ".png")))

    def check(s):
        p.get_by_text(s, exact=True).first.wait_for()

    try:
        p.goto(url + "#graph/pay_amount", wait_until="networkidle")
        check("演示环境")
        shot("graph")
        p.locator(".node").filter(has_text="支付客单价").click()
        p.locator(".panel-content h3").filter(has_text="支付客单价").wait_for()
        p.locator(".node").filter(has_text="支付金额").last.dblclick()
        p.goto(url + "#graph/pay_amount", wait_until="networkidle")
        p.locator(".graph-bar .degree select").select_option("2")
        shot("degree2")
        p.locator(".graph-bar .degree select").select_option("1")
        p.get_by_title("列表视图").click()
        p.locator("tbody button.textlink").first.click()
        check("关系详情")
        p.keyboard.press("Escape")
        p.get_by_title("图谱视图").click()
        print("graph passed", flush=True)
        click("逆向解析")
        click("SmartBI")
        click("填入示例")
        click("开始解析")
        check("渠道支付金额")
        shot("extract")
        click("核对口径并提交")
        code = "new_" + str(int(time.time()))
        p.locator("[name=code]").fill(code)
        p.locator("[name=aliases]").fill(code + "test")
        click("提交审核")
        p.locator("tbody tr").filter(has_text=code).click()
        click("通过并发布")
        p.locator(".dialog").wait_for(state="hidden")
        print("review passed", flush=True)
        click("Agent 调试")
        p.locator(".agent-form input").fill(code + "test")
        click("检索上下文")
        check("渠道支付金额")
        shot("agent")
        click("归因分析")
        click("开始分析")
        check("分组贡献")
        check("乘法分解")
        shot("rca")
        print("agent + rca passed", flush=True)
        click("数据源管理")
        click("导入元数据")
        click("填入示例")
        click("确认同步")
        click("订单中心")
        click("业务订单")
        check("资产详情")
        p.keyboard.press("Escape")
        click("指标管理")
        click("新建指标")
        p.locator("[name=name]").fill("订单测试合计")
        p.locator("[name=code]").fill("total_" + code)
        p.locator("[name=description]").fill("订单总额合计")
        p.locator("[name=grain]").fill("日")
        p.locator("[name=unit]").fill("元")
        click("添加来源表或上游指标")
        click("业务订单")
        p.locator("[name=formula]").fill("SUM(total)")
        click("提交审核")
        check("订单测试合计")
        print("source + forward passed", flush=True)
        # Use the same portable file samples served by the source release.
        examples = Path(__file__).resolve().parents[1] / "examples"
        click("逆向解析")
        for tab, file, expected in [
            ("FineReport", "finereport.cpt", "渠道支付金额"),
            ("FineReport", "finereport.frm", "支付总金额"),
            ("FineBI", "finebi.json", "成功支付金额"),
            ("业务主题", "smartbi-topic.json", "主题支付金额"),
            ("SQL 日志", "sql-history.csv", "出现 2 次"),
        ]:
            p.locator(".input-kinds button").filter(has_text=tab).first.click()
            p.locator('input[type="file"]').set_input_files(examples / file)
            click("开始解析")
            p.locator(".candidate").filter(has_text=expected).first.wait_for()
            shot("import-" + file.split(".")[0])
            p.locator(".candidate button.textlink").first.click()
            if file.endswith(".frm"):
                assert p.locator("[name=register_usage]").is_checked()
                p.locator("[name=unit]").fill("元")
                p.locator("[name=time_field]").fill("pay_time")
            if tab == "SQL 日志":
                assert p.locator("[name=register_usage]").count() == 0
                assert p.locator("[name=filters]").input_value() == "region = ?"
                p.locator("[name=filters]").fill("")
                p.locator("[name=unit]").fill("元")
            if tab == "业务主题":
                assert p.locator('[name="map.销售渠道"]').input_value() == "channel"
            new_code = "check_" + file.replace(".", "_").replace("-", "_") + "_" + code
            p.locator("[name=code]").fill(new_code)
            click("提交审核")
            p.locator("tbody tr").filter(has_text=new_code).click()
            click("通过并发布")
            p.locator(".dialog").wait_for(state="hidden")
            click("逆向解析")
        print("file upload, BI review and log cleanup passed", flush=True)
        click("资产目录")
        shot("catalog")
        click("权限管理")
        click("操作日志")
        p.locator(".user").click()
        click("业务分析师")
        p.locator("nav").get_by_text("权限管理").wait_for(state="hidden")
        assert p.locator("nav").get_by_text("权限管理").count() == 0
        p.keyboard.press("Control+k")
        p.locator(".dialog input").fill("结算金额")
        check("暂无匹配的记录")
        assert not errors, errors
        print("permissions passed")
    except:
        print("errors", errors)
        print(p.locator("body").inner_text()[-500:])
        shot("browser-error")
        raise
    finally:
        b.close()
