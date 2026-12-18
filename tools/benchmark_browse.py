"""Measure the same synthetic workspace against either UI. Never use an existing database."""

import argparse
import concurrent.futures
import json
import math
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def seed():
    from app import store

    if not store.DEMO or store.DB.exists():
        raise RuntimeError("seed requires a fresh disposable demo")
    store.setup()
    with store.connection() as db:
        for table in ["assets", "edges", "history", "proposals", "events"]:
            db.execute("DELETE FROM " + table)
        base = {
            "level": 1,
            "domain": "交易域",
            "version": 1,
            "updated": "2025-03-10T12:00:00+00:00",
            "owner": "演练账号",
            "aliases": [],
            "description": "合成数据",
            "origin": "离线样例",
            "bindings": {},
        }

        def asset(kind, code, name, **kwargs):
            item = {**base, "code": code, "kind": kind, "name": name, **kwargs}
            store.put(db, "assets", code, item)

        columns = [
            {"name": "amount", "type": "decimal", "comment": "金额"},
            {"name": "paid_at", "type": "date", "comment": "日期"},
        ]
        for j in range(20):
            columns.append(
                {"name": f"dim{j}", "type": "varchar", "comment": f"维度{j}"}
            )
            asset("dimension", f"d{j}", f"维度{j}")
        asset("table", "fact.sales", "交易明细表", columns=columns, engine="PostgreSQL")
        asset("term", "term1", "回款术语")
        count = 0
        for i in range(5803):
            code = f"m{i:05}"
            asset(
                "metric",
                code,
                f"零售交易额{i:05}",
                sources=["fact.sales"],
                bindings={"fact.sales": 1},
                formula="SUM(amount)",
                unit="元",
                time_field="paid_at",
                grain="日",
                metric_type="原子指标",
                aliases=[f"实收{i:05}", f"到账{i:05}"],
                dimensions=["维度0"],
                filters="",
                level=1,
                description="按支付时间汇总已支付订单，不包含失败记录。" * 4,
                evidence="已通过离线统计口径复核，须核对账期与币种。" * 13,
            )
            for j in range(7 + (i < 2379)):
                k = f"edge{count}"
                store.put(
                    db,
                    "edges",
                    k,
                    {
                        "id": k,
                        "src": f"d{(i + j) % 20}",
                        "dst": code,
                        "label": "分析维度",
                        "auto": False,
                        "note": "维度与指标关联，按业务规则分组统计",
                        "threshold": None,
                    },
                )
                count += 1
        assert count == 43000


def stats(times):
    return {
        "n": len(times),
        "median_ms": round(statistics.median(times), 2),
        "p95_ms": round(sorted(times)[math.ceil(len(times) * 0.95) - 1], 2),
    }


def verify_browse(browser, url):
    from playwright.sync_api import expect

    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(5000)
    errors = []
    calls = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: calls.append(r.url.removeprefix(url)))
    page.on(
        "response",
        lambda r: (
            errors.append(str(r.status) + " " + r.url) if r.status >= 400 else None
        ),
    )
    try:
        page.goto(url + "/#catalog")
        rows = page.locator("main tbody tr")
        expect(rows).to_have_count(20)
        expect(rows.first).to_contain_text("m05802")
        page.get_by_label("下一页", exact=True).first.click()
        expect(rows.first).to_contain_text("m05782")
        page.locator("main .searchbox input").fill("实收00000")
        expect(rows).to_have_count(1)
        expect(rows.first).to_contain_text("m00000")
        assert not any(path.startswith("/api/assets/") for path in calls)
        rows.first.click()
        page.get_by_text("资产详情", exact=True).first.wait_for()
        page.wait_for_load_state("networkidle")
        assert "/api/assets/m00000" in calls
        page.goto(url + "/#graph/fact.sales")
        nodes = page.locator(".node")
        expect(nodes).to_have_count(11)
        page.get_by_label("下一页", exact=True).first.click()
        expect(page.locator(".graph-pages")).to_contain_text("11–20")
        field = page.get_by_label("搜索关联资产")
        field.fill("到账00000")
        field.press("Enter")
        expect(nodes).to_have_count(2)
        expect(nodes.filter(has_text="零售交易额00000")).to_have_count(1)
        page.locator(".relation-search").get_by_text("清除").click()
        expect(nodes).to_have_count(11)
        expect(field).to_have_value("")
        page.get_by_label("关系深度").select_option("2")
        field.fill("维度19")
        field.press("Enter")
        expect(page.locator(".graph-pages")).to_contain_text("已补全中心路径")
        expect(nodes.filter(has_text="维度19")).to_have_count(1)
        page.set_viewport_size({"width": 390, "height": 844})
        expect(field).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert "/api/state" not in calls
        assert not errors, errors
    finally:
        page.close()


def browser_tests(url, repeats, legacy):
    from playwright.sync_api import sync_playwright

    result = {}
    switches = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.environ.get("CHROMIUM", "/usr/bin/chromium"),
            args=["--no-sandbox"],
        )
        try:
            for name, route, selector in [
                ("catalog", "catalog", "main tbody tr"),
                ("graph", "graph/m05802", ".node"),
                ("hub", "graph/fact.sales", ".node"),
            ]:
                times = []
                for _ in range(repeats):
                    page = browser.new_page(viewport={"width": 1440, "height": 900})
                    try:
                        errors = []
                        page.on(
                            "pageerror", lambda e, errors=errors: errors.append(str(e))
                        )
                        # Timestamp inside Chromium: locator polling latency must not
                        # become part of the measured interval.
                        page.add_init_script(
                            """
                        window.measureReady = (selector, start) => new Promise(resolve => {
                          const observer=new MutationObserver(() => {
                            if(!document.querySelector(selector))return;
                            observer.disconnect();
                            requestAnimationFrame(() => requestAnimationFrame(() => resolve(performance.now()-start)));
                          });
                          observer.observe(document,{subtree:true, childList:true});
                        });
                        window.firstPaint = window.measureReady("""
                            + json.dumps(selector)
                            + """,0);
                        """
                        )
                        page.goto(url + "/#" + route, wait_until="commit")
                        page.locator(selector).first.wait_for(timeout=90000)
                        times.append(page.evaluate("() => window.firstPaint"))
                        elements = page.locator(selector).count()
                        if name == "graph":
                            for label, marker in [
                                ("资产目录", "main tbody tr"),
                                ("语义图谱", ".node"),
                            ]:
                                elapsed = page.evaluate(
                                    """([label,marker])=>{
                                  const btn=[...document.querySelectorAll("nav button")].find(b=>b.innerText.trim()===label);
                                  const done=window.measureReady(marker,performance.now());
                                  btn.click();
                                  return Promise.race([done,new Promise((_,reject)=>setTimeout(()=>reject("no view"),90000))]);
                                }""",
                                    [label, marker],
                                )
                                switches.setdefault(label, []).append(elapsed)
                        if errors:
                            raise RuntimeError(errors)
                    finally:
                        page.close()
                result[name] = {**stats(times), "elements": elements}
                print(name, result[name], file=sys.stderr, flush=True)
            for label, values in switches.items():
                result["switch_" + label] = stats(values)
            if not legacy:
                verify_browse(browser, url)
                print("Large workspace regression OK", file=sys.stderr)
        finally:
            browser.close()
    print(json.dumps(result))


def run(args):
    import httpx

    root = Path(args.repo).resolve()
    script = Path(__file__).resolve()
    with tempfile.TemporaryDirectory() as work:
        env = {
            "PATH": os.environ["PATH"],
            "HUB_DEMO": "1",
            "HUB_DATABASE": str(Path(work) / "fixture.db"),
            "PYTHONPATH": str(root),
        }
        subprocess.run(
            [sys.executable, str(script), "--seed"], cwd=root, env=env, check=True
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        start = time.perf_counter()
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--port",
                str(port),
                "--no-access-log",
                "--log-level",
                "warning",
            ],
            cwd=root,
            env=env,
        )
        try:
            with httpx.Client(base_url=url, timeout=90, trust_env=False) as client:
                for _ in range(200):
                    if proc.poll() is not None:
                        raise RuntimeError("startup failure")
                    try:
                        client.get("/").raise_for_status()
                        break
                    except httpx.TransportError:
                        time.sleep(0.05)
                result = {"startup_ms": round((time.perf_counter() - start) * 1000, 1)}

                def request(key, i=0):
                    start = time.perf_counter()
                    if key == "context":
                        resp = client.post(
                            "/api/agent/context",
                            json={"question": f"昨天实收{i:05}是多少"},
                        )
                    else:
                        resp = client.get("/api/" + key)
                    elapsed = (time.perf_counter() - start) * 1000
                    resp.raise_for_status()
                    if key == "context":
                        assert resp.json()["items"][0]["metric"]["code"] == f"m{i:05}"
                    return elapsed, len(resp.content)

                for key in (
                    ["state"]
                    if args.legacy
                    else [
                        "state?view=shell",
                        "catalog",
                        "graph?root=m05802",
                        "graph?root=fact.sales",
                        "graph?root=m05802&depth=2",
                        "state",
                    ]
                ) + ["context"]:
                    cold, size = request(key)
                    times = [request(key, i + 1)[0] for i in range(args.samples)]
                    result[key] = {
                        **stats(times),
                        "first_ms": round(cold, 2),
                        "body_bytes": size,
                    }
                    print(key, result[key], flush=True, file=sys.stderr)
                k = "state" if args.legacy else "catalog"
                start = time.perf_counter()
                with concurrent.futures.ThreadPoolExecutor(8) as pool:
                    times = list(pool.map(lambda _: request(k)[0], range(8)))
                result["parallel_8"] = {
                    **stats(times),
                    "wall_ms": round((time.perf_counter() - start) * 1000, 2),
                }
                print("parallel_8", result["parallel_8"], file=sys.stderr, flush=True)
                if args.browser:
                    b = subprocess.check_output(
                        [
                            args.browser,
                            str(script),
                            "--browser-worker",
                            url,
                            "--pages",
                            str(args.pages),
                            *(["--legacy"] if args.legacy else []),
                        ],
                        text=True,
                        cwd=root,
                    )
                    result["browser"] = json.loads(b)
                print(json.dumps(result, ensure_ascii=False, indent=2))
        finally:
            proc.terminate()
            proc.wait(timeout=20)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--legacy", action="store_true", help="measure the old UI's full-state request"
    )
    parser.add_argument("--repo", default=".")
    parser.add_argument("--browser", help="Python executable with playwright installed")
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--pages", type=int, default=3)
    parser.add_argument("--browser-worker", help=argparse.SUPPRESS)
    parser.add_argument("--seed", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.seed:
        seed()
    elif args.browser_worker:
        browser_tests(args.browser_worker, args.pages, args.legacy)
    else:
        run(args)
