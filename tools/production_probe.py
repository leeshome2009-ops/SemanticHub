"""Isolated checks for SemanticHub v1.1. Run as a new process from the repo root.

    .venv/bin/python -m tools.production_probe
    .venv/bin/python -m tools.production_probe --bench

Observed responses are evidence, not the desired behaviour of a production system.
The runner creates its own demo catalog and uses an in-process ASGI transport.
"""

import argparse
import asyncio
import json
import math
import os
import platform
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
CONTEXT = "/api/agent/context"


def orders_example():
    """Check independent reference arithmetic. No warehouse queries."""
    db = sqlite3.connect(":memory:")
    try:
        sql = (ROOT / "docs/verification/trade.sql").read_text(encoding="utf-8")
        rows = db.execute(sql).fetchall()
        if len(rows) != 12 or any(expected != actual for _, expected, actual in rows):
            raise ValueError(f"Unexpected reference results: {rows!r}")
        return {name: actual for name, _, actual in rows}
    finally:
        db.close()


async def post(client, url, **body):
    return (await client.post(url, json=body)).raise_for_status().json()


def codes(response):
    return [i["metric"]["code"] for i in response["items"]]


async def observations(admin, agent):
    cases = json.loads((ROOT / "examples/questions.json").read_text(encoding="utf-8"))
    failures = []
    for case in cases:
        r = await post(agent, CONTEXT, question=case["question"], limit=20)
        refs = {
            f
            for i in r["items"]
            for group in i["referenced_fields"].values()
            for f in group
        }
        if (
            r["status"] != case["status"]
            or set(codes(r)) != set(case["codes"])
            or not set(case.get("fields", [])) <= refs
        ):
            failures.append(case["question"])

    output = {"golden": {"total": len(cases), "failures": failures}, "questions": []}

    async def lookup(question, **extra):
        r = await post(agent, CONTEXT, question=question, **extra)
        output["questions"].append(
            dict(
                question=question,
                **extra,
                status=r["status"],
                matched_count=r["matched_count"],
                codes=codes(r),
            )
        )
        return r

    gmv = (await lookup("上周按设备型号看GMV"))["items"][0]
    output["gmv_context"] = {
        "fields": gmv["referenced_fields"],
        "dimension_fields": gmv["dimension_fields"],
        "columns": [c["name"] for s in gmv["lineage"] for c in s.get("columns", [])],
    }
    await lookup("扣除退款的GMV")
    await lookup("不看GMV，只看退款金额")
    await lookup("过去七天已支付的GMV")
    await lookup("GMV比上月下滑了多少")
    await lookup("支付金额和退款金额", limit=1)
    await lookup("退款金额", code="pay_amount")
    await lookup("结算金额")
    common = {"domain": "交易域", "owner": "演示评审员", "description": "隔离测试样例"}

    async def publish(**spec):
        req = await admin.post("/api/proposals", json={**common, **spec})
        status = {"proposal_http": req.status_code}
        if req.is_success:
            res = await admin.post(
                "/api/review/" + req.json()["id"], json={"action": "approve"}
            )
            status["review_http"] = res.status_code
        return status

    output["topic"] = await publish(
        kind="topic", code="trade_scope", name="交易经营主题"
    )
    if output["topic"].get("review_http") == 200:
        await post(
            admin, "/api/edges", src="pay_amount", dst="trade_scope", label="主题引用"
        )
        await lookup("交易经营主题的退款率")

    candidate = (
        await post(
            admin,
            "/api/extract",
            format="SQL",
            name="订单",
            content="SELECT SUM(p.pay_amount) AS probe_gross FROM dwd.payment p "
            "LEFT JOIN dwd.refund r ON p.order_id = r.order_id "
            "WHERE p.pay_status='SUCCESS'",
        )
    )["candidates"][0]
    output["reverse"] = {
        k: candidate[k]
        for k in ("formula", "sources", "filters", "warnings", "evidence")
    }
    history = await post(
        admin,
        "/api/extract",
        format="SQL日志",
        name="两种支付状态",
        content=json.dumps(
            [
                {
                    "sql": "SELECT SUM(pay_amount) AS probe_hist FROM dwd.payment WHERE pay_status='"
                    + state
                    + "'"
                }
                for state in ("SUCCESS", "FAILED")
            ]
        ),
    )
    output["log_templates"] = {
        "stats": history["stats"],
        "filters": [item["filters"] for item in history["candidates"]],
        "frequencies": [
            item["provenance"]["frequency"] for item in history["candidates"]
        ],
    }
    defaults = {
        "kind": "metric",
        "unit": "元",
        "grain": "日",
        "formula": "SUM(pay_amount)",
        "sources": ["dwd.payment"],
        "time_field": "pay_time",
    }
    output["definitions"] = {}
    for key, edits in {
        "sum_string": {"formula": "SUM(pay_status)"},
        "time_bigint": {"time_field": "user_id"},
        "unbound_dimension": {"dimensions": ["不存在的维度"]},
        "non_boolean_filter": {"filters": "pay_amount"},
        "unit_mismatch": {"formula": "SUM(pay_amount) + COUNT(DISTINCT user_id)"},
        "join_unspecified": {
            "formula": "SUM(pay_amount) - SUM(refund_amount)",
            "sources": ["dwd.payment", "dwd.refund"],
        },
        "missing_field_control": {"formula": "SUM(no_such_field)"},
    }.items():
        spec = {**defaults, **edits, "code": "probe_" + key, "name": "探针" + key}
        result = await publish(**spec)
        if result.get("review_http") == 200:
            r = await post(agent, CONTEXT, question=spec["name"])
            result["agent_codes"] = codes(r)
        output["definitions"][key] = result

    # Replay the seed definition, then edit only a display comment.
    assets = (await admin.get("/api/state")).raise_for_status().json()["assets"]
    base = next(a for a in assets if a["code"] == "dwd.payment")
    table = {k: base[k] for k in ("code", "name", "description", "columns")}
    data = {
        "source": base["origin"],
        "engine": base["engine"],
        "domain": base["domain"],
        "level": base["level"],
        "tables": [table],
    }
    unchanged = await post(admin, "/api/snapshots", **data)
    table["columns"][-1]["comment"] += "（注释修订）"
    changed = await post(admin, "/api/snapshots", **data)
    output["comment_only"] = {
        "unchanged": unchanged["changed"],
        "changed": changed["changed"],
        "gmv_after": (await post(agent, CONTEXT, question="GMV"))["status"],
    }
    return output


def phases(store, repeats=20):
    """Isolated stage costs. Separate run. No HTTP, lock queue, audit or commit."""
    from app.analysis import context
    from app.model import Query

    q = Query(question="上周 GMV 为什么下降？")
    samples = []
    with store.connection() as db:
        role = store.get(db, "roles", "agent")
        for _ in range(repeats + 2):
            start = time.perf_counter()
            assets, edges = store.visibility(db, role)
            boundary = time.perf_counter()
            r = context(q, assets, edges)
            end = time.perf_counter()
            if codes(r) != ["pay_amount"]:
                raise ValueError("Unexpected response")
            samples.append(((boundary - start) * 1000, (end - boundary) * 1000))
            del assets, edges, r
    vis, match = zip(*samples[2:], strict=True)
    return {
        "repeats": repeats,
        "visibility_median_ms": round(statistics.median(vis), 2),
        "context_median_ms": round(statistics.median(match), 2),
    }


async def benchmark(agent, store, n):
    results = []
    stages = []
    previous = 0
    for extra in (0, 1000, 10000):
        with store.connection() as db:
            template = store.get(db, "assets", "pay_amount")
            for i in range(previous, extra):
                code = f"synthetic_{i}"
                store.put(
                    db,
                    "assets",
                    code,
                    {
                        **template,
                        "name": f"合成交易额{i}",
                        "code": code,
                        "aliases": [f"示例别称{i}"],
                    },
                )
            total = db.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
            visible = len(store.visibility(db, store.get(db, "roles", "agent"))[0])
        previous = extra
        for parallel, code in [(1, ""), (8, ""), (1, "pay_amount")]:

            async def one(code=code):
                start = time.perf_counter()
                r = await post(
                    agent, CONTEXT, question="上周 GMV 为什么下降？", code=code
                )
                if r["status"] != "matched" or codes(r) != ["pay_amount"]:
                    raise ValueError("Unexpected response")
                return 1000 * (time.perf_counter() - start)

            for _ in range(3):
                await one()

            async def worker(parallel=parallel):
                return [await one() for _ in range(n // parallel)]

            start = time.perf_counter()
            timings = sorted(
                t
                for group in await asyncio.gather(*(worker() for _ in range(parallel)))
                for t in group
            )
            elapsed = time.perf_counter() - start
            results.append(
                {
                    "total": total,
                    "visible": visible,
                    "concurrency": parallel,
                    "code": code,
                    "requests": len(timings),
                    "median_ms": round(statistics.median(timings), 2),
                    "p95_ms": round(timings[math.ceil(0.95 * len(timings)) - 1], 2),
                    "rps": round(len(timings) / elapsed, 2),
                }
            )
        stages.append({"total": total, **phases(store)})
    return {"end_to_end": results, "stages": stages}


async def run(bench, requests):
    with tempfile.TemporaryDirectory(prefix="sh-review-") as temp:
        os.environ.update(
            HUB_DATABASE=str(Path(temp) / "catalog.sqlite3"),
            HUB_USERS="{}",
            HUB_DEMO="1",
            HUB_SESSION_KEY="isolated-demo-only",
        )
        from app import main, store

        if store.DB != Path(temp) / "catalog.sqlite3" or not store.DEMO:
            raise RuntimeError(
                "Run as a standalone process in an isolated demo database"
            )
        opts = {
            "transport": httpx.ASGITransport(app=main.app),
            "base_url": "http://test",
        }
        async with (
            main.lifespan(main.app),
            httpx.AsyncClient(**opts) as admin,
            httpx.AsyncClient(**opts) as agent,
        ):
            await post(agent, "/api/session", role="agent")
            if (await agent.get("/api/state")).status_code != 403:
                raise RuntimeError("Agent role was not activated")
            result = {
                "python": platform.python_version(),
                "sqlite": sqlite3.sqlite_version,
            }
            if bench:
                result["benchmark"] = await benchmark(agent, store, requests)
            else:
                result["catalog"] = await observations(admin, agent)
                result["separate_arithmetic_example"] = orders_example()
            return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bench", action="store_true", help="time in-process Agent context calls"
    )
    parser.add_argument(
        "--requests",
        type=int,
        default=64,
        help="sample size per setting, multiple of 8",
    )
    args = parser.parse_args()
    if args.requests < 8 or args.requests % 8:
        parser.error("--requests must be a positive multiple of 8")
    print(
        json.dumps(
            asyncio.run(run(args.bench, args.requests)), ensure_ascii=False, indent=2
        )
    )
