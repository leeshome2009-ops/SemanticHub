import hashlib
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app.main as service
from app import store
from collector import collect

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def example(filename):
    return json.loads((EXAMPLES / filename).read_text())


class DemoTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for obj, key, value in [
            (store, "DB", Path(tmp.name) / "test.sqlite"),
            (store, "DEMO", True),
            (service, "DEMO", True),
        ]:
            objpatch = patch.object(obj, key, value)
            objpatch.start()
            self.addCleanup(objpatch.stop)
        self.client = self.enterContext(TestClient(service.app))

    def post(self, path, expected=200, **body):
        r = self.client.post("/api/" + path, json=body)
        self.assertEqual(r.status_code, expected, r.text)
        return r.json()

    def state(self):
        return self.client.get("/api/state").json()

    def asset(self, code):
        return next(a for a in self.state()["assets"] if a["code"] == code)

    def context(self, q):
        return self.post("agent/context", question=q)

    def sample(self):
        return {
            "kind": "metric",
            "code": "ordered",
            "name": "下单数量",
            "unit": "笔",
            "domain": "交易域",
            "owner": "李文博",
            "grain": "日",
            "aliases": ["下单量"],
            "description": "统计所有去重订单数量",
            "sources": ["dwd.payment"],
            "formula": "COUNT(DISTINCT order_id)",
        }

    def test_context_and_ambiguity(self):
        result = self.context("本月GMV下降了吗")
        self.assertEqual(result["status"], "matched")
        item = result["items"][0]
        self.assertEqual(item["metric"]["code"], "pay_amount")
        self.assertEqual(item["metric"]["time_field"], "pay_time")
        self.assertIn("pay_status", item["referenced_fields"]["dwd.payment"])
        self.assertEqual(self.context("净支付金额")["matched_count"], 1)
        self.assertEqual(self.context("GMV和客单价")["status"], "clarify")
        self.assertEqual(self.context("不存在的口径")["status"], "no_match")
        self.assertEqual(
            self.context("付款成功")["items"][0]["metric"]["code"], "pay_orders"
        )

    def test_review_lifecycle(self):
        d = self.sample()
        key = self.post("proposals", **d)["id"]
        self.assertEqual(self.context("下单量")["status"], "no_match")
        self.post("proposals", 409, **d)
        self.post("review/" + key, action="approve")
        self.post("review/" + key, 409, action="approve")
        self.assertEqual(self.context("下单量")["items"][0]["metric"]["version"], 1)
        d.update(version=1, aliases=["下单笔数"])
        key = self.post("proposals", **d)["id"]
        self.assertEqual(self.context("下单量")["status"], "matched")
        self.post("review/" + key, action="reject", note="需补充过滤范围")
        self.assertEqual(self.context("下单笔数")["status"], "no_match")
        key = self.post("proposals", **d)["id"]
        self.post("review/" + key, action="approve")
        self.assertEqual(self.context("下单笔数")["items"][0]["metric"]["version"], 2)
        self.assertEqual(len(self.client.get("/api/history/ordered").json()), 2)

    def test_drift(self):
        key = self.post("proposals", **self.sample())["id"]
        table = self.asset("dwd.payment")
        payload = {k: table[k] for k in ("engine", "domain", "level")}
        payload.update(
            source=table["origin"],
            tables=[{k: table[k] for k in ["code", "name", "description", "columns"]}],
        )
        self.assertEqual(self.post("snapshots", **payload)["changed"], 0)
        payload["tables"][0]["columns"][0]["comment"] = "修订"
        self.assertEqual(self.post("snapshots", **payload)["changed"], 1)
        self.post("review/" + key, 409, action="approve")
        for q in ["净支付金额", "支付金额", "支付订单数"]:
            self.assertEqual(self.context(q)["status"], "no_match")
        self.assertTrue(self.asset("net_amount")["stale"])

    def test_permissions(self):
        self.post("session", role="viewer")
        s = self.state()
        self.assertFalse(s["events"] or s["proposals"] or s["roles"])
        self.assertNotIn("fin.ledger", json.dumps(s))
        self.assertEqual(self.context("结算金额")["status"], "no_match")
        self.post("proposals", 403, **self.sample())
        self.post("snapshots", 403, **example("snapshot.json"))
        self.post("session", role="agent")
        self.assertEqual(self.client.get("/api/state").status_code, 403)
        self.assertEqual(self.context("日活跃用户数")["status"], "no_match")
        self.assertEqual(self.context("GMV")["status"], "matched")
        self.post("session", role="admin")
        r = self.client.put("/api/roles/agent", json={"level": 1, "domains": []})
        self.assertEqual(r.status_code, 200)
        self.post("session", role="agent")
        self.assertEqual(self.context("GMV")["status"], "no_match")

    def test_upstream_visibility(self):
        d = self.sample()
        d.update(domain="商品域")
        key = self.post("proposals", **d)["id"]
        self.post("review/" + key, action="approve")
        self.client.put("/api/roles/viewer", json={"level": 1, "domains": ["商品域"]})
        self.post("session", role="viewer")
        self.assertFalse(any(a["code"] == "ordered" for a in self.state()["assets"]))

    def test_extract(self):
        for kind, name in [
            ("帆软", "finereport.xml"),
            ("SmartBI", "smartbi.json"),
            ("Python", "service.py"),
        ]:
            r = self.post(
                "extract", format=kind, name=name, content=(EXAMPLES / name).read_text()
            )
            self.assertEqual(len(r["candidates"]), 1)
            a = r["candidates"][0]
            self.assertEqual(a["sources"], ["dwd.payment"])
            self.assertIn("SUCCESS", a["filters"])
            if kind == "SmartBI":
                self.assertIn("渠道成交额", a["aliases"])
        sql = "SELECT channel,SUM(pay_amount) AS gmv, COUNT(*) AS n FROM dwd.payment GROUP BY channel"
        r = self.post("extract", format="SQL", name="日报", content=sql)
        self.assertEqual(len(r["candidates"]), 2)
        self.post(
            "extract",
            422,
            format="Python",
            name="动态",
            content='sql = f"SELECT SUM({field}) FROM events"',
        )

    def test_reverse_usage(self):
        r = self.post(
            "extract",
            format="SmartBI",
            name="渠道经营分析",
            content=(EXAMPLES / "smartbi.json").read_text(),
        )
        d = r["candidates"][0]
        d.pop("warnings")
        key = self.post("proposals", **d, owner="许佳")["id"]
        self.post("review/" + key, action="approve")
        item = self.context("渠道成交额")["items"][0]
        self.assertIn(
            "渠道经营分析",
            [e["name"] for e in item["relations"] if e["label"] == "报表引用"],
        )

    def extract_sample(self, kind, name):
        return self.post(
            "extract",
            format=kind,
            name="运营中心",
            content=(EXAMPLES / name).read_text(),
        )

    def accept_candidate(self, candidate):
        body = {**candidate, "owner": "陈明"}
        body.pop("warnings", None)
        key = self.post("proposals", **body)["id"]
        self.post("review/" + key, action="approve")

    def test_finereport_multiple_datasets(self):
        r = self.extract_sample("FineReport", "finereport.cpt")
        self.assertEqual(len(r["candidates"]), 2)
        amount, orders = r["candidates"]
        self.assertEqual(amount["name"], "渠道支付金额")
        self.assertEqual(orders["provenance"]["dataset"], "渠道订单分析")
        self.assertIn("分渠道成交额", amount["aliases"])
        for c in r["candidates"]:
            self.accept_candidate(c)
        refs = [
            e
            for e in self.state()["edges"]
            if e["src"].startswith("fr_") and e["label"] == "报表引用"
        ]
        self.assertEqual(len(refs), 2)
        self.assertEqual(refs[0]["dst"], refs[1]["dst"])

    def test_finebi_dataset(self):
        amount, users = self.extract_sample("FineBI", "finebi.json")["candidates"]
        self.assertEqual(amount["formula"], "SUM(pay_amount)")
        self.assertEqual(users["formula"], "COUNT(DISTINCT user_id)")
        self.assertEqual(amount["time_field"], "pay_time")
        self.assertEqual(amount["dimension_columns"], {"销售渠道": "channel"})
        self.assertEqual(self.context("有效交易额")["status"], "no_match")
        self.accept_candidate(amount)
        r = self.context("有效交易额")["items"][0]
        self.assertEqual(r["dimension_fields"]["销售渠道"], "dwd.payment.channel")
        self.assertIn(
            "dataset", [e["kind"] for e in r["relations"] if e["label"] == "数据集引用"]
        )

    def test_smartbi_topics(self):
        for kind in ("SmartBI", "SmartBI业务主题"):
            r = self.extract_sample(kind, "smartbi-topic.json")
            self.assertEqual(
                r["candidates"][0]["origin"], "SmartBI业务主题 · 交易经营主题"
            )
        for a in r["candidates"]:
            self.accept_candidate(a)
        r = self.context("主题成交额")["items"][0]
        self.assertIn(
            "交易经营主题", [e["name"] for e in r["relations"] if e["kind"] == "topic"]
        )
        self.assertEqual(
            len([a for a in self.state()["assets"] if a["kind"] == "topic"]), 1
        )
        self.assertEqual(self.context("交易经营主题有哪些指标")["matched_count"], 2)
        self.assertEqual(self.context("交易经营主题的主题订单量")["matched_count"], 1)

    def test_unbound_dimension(self):
        c = self.extract_sample("FineBI", "finebi.json")["candidates"][0]
        c.pop("warnings")
        c["dimension_columns"]["销售渠道"] = "wrong_column"
        self.post("proposals", 422, **c, owner="陈明")

    def test_log_import_and_approval(self):
        r = self.extract_sample("SQL日志", "sql-history.csv")
        self.assertEqual(r["skipped"], 2)
        self.assertEqual(r["stats"]["accepted"], 3)
        self.assertEqual(r["stats"]["duplicates"], 1)
        self.assertEqual(r["stats"]["unique"], 2)
        c = r["candidates"][0]
        self.assertFalse(c["register_usage"])
        self.assertEqual(c["provenance"]["frequency"], 2)
        self.assertNotIn("华北", json.dumps(r, ensure_ascii=False))
        self.assertEqual(c["filters"], "region = ?")
        c.pop("warnings")
        c.update(owner="陈明", unit="元")
        self.post("proposals", 422, **c)
        c.update(filters="", grain="日", description="在选定渠道汇总订单支付金额")
        self.accept_candidate(c)
        a = self.asset(c["code"])
        self.assertEqual(a["provenance"]["frequency"], 2)
        self.assertFalse(
            any(
                e["src"] == a["code"] and e["label"] == "服务引用"
                for e in self.state()["edges"]
            )
        )

    def test_history_dialects_formats_and_privacy(self):
        for dialect in ("mysql", "postgres", "hive", "starrocks", "clickhouse"):
            q = "SELECT SUM(pay_amount) AS rec FROM dwd.payment WHERE region='hidden-value' AND user_id=998012 /* private-comment */"
            doc = json.dumps({"query_text": q, "user": "hidden-user"})
            for content in [
                q + ";",
                "sql_text\tuser\n" + q + "\thidden-user",
                doc + "\ninvalid\n" + doc,
                json.dumps([{"sql": q}]),
            ]:
                result = self.post(
                    "extract",
                    format="SQL日志",
                    name="测试",
                    dialect=dialect,
                    content=content,
                )
                self.assertEqual(len(result["candidates"]), 1)
                for forbidden in (
                    "hidden-value",
                    "hidden-user",
                    "998012",
                    "private-comment",
                ):
                    self.assertNotIn(forbidden, json.dumps(result))
        self.assertNotIn("hidden-value", json.dumps(self.state()))

    def test_history_skips_invalid_records(self):
        inputs = [
            {"query": "SELECT SUM("},
            {"sql": "SELECT COUNT(1) AS n FROM dwd.payment"},
            {"sql": "DELETE FROM a"},
            {"sql": "select * from dwd.payment"},
            {"sql": "SELECT SUM(${field}) FROM dwd.payment"},
        ]
        r = self.post(
            "extract", format="SQL日志", content=json.dumps(inputs), name="测试"
        )
        self.assertEqual(r["skipped"], 4)
        self.assertEqual(r["candidates"][0]["formula"], "COUNT(*)")
        self.post("session", role="viewer")
        self.post(
            "extract", 403, format="SQL日志", content=json.dumps(inputs), name="测试"
        )

    def test_repeated_codes_and_truncation(self):
        rows = [f"SELECT SUM(a{i}) AS total FROM x" for i in range(102)]
        r = self.post("extract", format="SQL日志", name="测试", content="\n".join(rows))
        self.assertEqual(r["stats"]["truncated"], 2)
        self.assertEqual(len(r["candidates"]), 100)
        self.assertTrue(
            any("相同指标编码" in w for w in r["candidates"][0]["warnings"])
        )

    def test_topic_from_detail_sql(self):
        data = {
            "subject": {
                "name": "支付主题",
                "sql": "SELECT channel, order_id FROM dwd.payment p WHERE p.pay_status='SUCCESS'",
                "measures": [
                    {
                        "name": "订单数量",
                        "code": "paid_rows",
                        "column": "order_id",
                        "aggregation": "COUNT_DISTINCT",
                        "unit": "笔",
                    }
                ],
            }
        }
        rec = self.post(
            "extract", format="SmartBI", name="交易中心", content=json.dumps(data)
        )["candidates"][0]
        self.assertEqual(rec["origin"], "SmartBI业务主题 · 支付主题")
        self.assertIn("SUCCESS", rec["filters"])
        self.assertEqual(rec["sources"], ["dwd.payment"])
        self.accept_candidate(rec)

    def test_audit_exports(self):
        query = "SELECT SUM(pay_amount) AS gross FROM dwd.payment"
        for dialect, content in [
            (
                "starrocks",
                "[query] |State=OK|Stmt="
                + query
                + "|Digest=abc\n[query] |State=ERR|Stmt="
                + query,
            ),
            (
                "postgres",
                "2026-03-01 LOG: duration: 123 ms statement: "
                + query
                + "\n2026-03-02 LOG: checkpoint complete",
            ),
            (
                "clickhouse",
                json.dumps(
                    [
                        {"type": "QueryStart", "query": query},
                        {"type": "QueryFinish", "query": query},
                    ]
                ),
            ),
        ]:
            r = self.post(
                "extract",
                format="SQL日志",
                name="交易中心",
                dialect=dialect,
                content=content,
            )
            self.assertEqual(r["skipped"], 1)
            self.assertEqual(r["candidates"][0]["provenance"]["frequency"], 1)
            self.assertEqual(r["candidates"][0]["sources"], ["dwd.payment"])

    def test_rules(self):
        d = example("attribution.json")
        result = self.post("agent/attribution", **d)
        self.assertEqual(result["total"]["delta"], -90000)
        self.assertAlmostEqual(sum(r["contribution"] for r in result["rows"]), 100)
        self.assertTrue(all(r["hit"] for r in result["rules"]))
        self.assertTrue(result["decomposition"]["verified"])
        self.assertAlmostEqual(
            sum(r["effect"] for r in result["decomposition"]["effects"]),
            -90000,
            delta=1,
        )
        d["factors"]["pay_orders"]["current"] = 3
        self.assertFalse(
            self.post("agent/attribution", **d)["decomposition"]["verified"]
        )
        d["rows"] = [{"segment": "a", "previous": 0, "current": 0}]
        result = self.post("agent/attribution", **d)
        self.assertIsNone(result["rows"][0]["contribution"])
        self.assertIsNone(result["total"]["rate"])
        d["code"] = "pay_aov"
        self.post("agent/attribution", 422, **d)

    def test_invalid_field(self):
        d = self.sample()
        d["formula"] = "SUM(field_not_in_catalog)"
        self.post("proposals", 422, **d)
        d["formula"] = "COUNT(*)"
        d["sources"] = ["ordered"]
        self.post("proposals", 422, **d)

    def test_collector(self):
        db = sqlite3.connect(":memory:")
        db.execute("create table orders(order_id integer, total real)")
        data = collect("SQLite", db, "main")
        db.close()
        self.assertEqual(len(data[0]["columns"]), 2)
        snap = example("snapshot.json")
        snap.update(engine="SQLite", tables=data)
        self.assertEqual(self.post("snapshots", **snap)["changed"], 1)
        self.assertEqual(self.post("snapshots", **snap)["changed"], 0)

    def test_edge(self):
        arg = {
            "src": "pay_users",
            "dst": "pay_amount",
            "label": "影响因素",
            "threshold": 12,
        }
        key = self.post("edges", **arg)["id"]
        self.post("edges", 409, **arg)
        self.assertIn(
            key, [v["id"] for v in self.context("GMV")["items"][0]["relations"]]
        )
        r = self.client.request("DELETE", "/api/edges/" + key, json={})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(
            key, [v["id"] for v in self.context("GMV")["items"][0]["relations"]]
        )

    def test_concurrent_review(self):
        key = self.post("proposals", **self.sample())["id"]

        def job(i):
            return (
                self.client.post(
                    "/api/review/" + key, json={"action": "approve"}
                ).status_code
                if i < 2
                else self.client.post(
                    "/api/agent/context", json={"question": "GMV"}
                ).status_code
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            codes = list(pool.map(job, range(25)))
        self.assertEqual(codes.count(409), 1)
        self.assertEqual(codes.count(200), 24)

    def test_snapshot_rollback(self):
        d = example("snapshot.json")
        d["tables"].append({**d["tables"][0], "code": "pay_amount"})
        self.post("snapshots", 409, **d)
        self.assertFalse(
            any(a["code"] == "public.orders" for a in self.state()["assets"])
        )


class PrivateTest(unittest.TestCase):
    def test_production(self):
        users = {
            name: {"role": "admin", "sha256": hashlib.sha256(name.encode()).hexdigest()}
            for name in ["actor-one", "actor-two"]
        }
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(store, "DB", Path(tmp) / "private.db"),
            patch.object(store, "DEMO", False),
            patch.object(service, "DEMO", False),
            patch.object(service, "USERS", users),
            TestClient(service.app, base_url="https://testserver") as c,
        ):
            self.assertEqual(c.get("/api/state").status_code, 401)
            self.assertEqual(
                c.post("/api/session", json={"role": "admin"}).status_code, 401
            )
            self.assertEqual(
                c.post("/api/session", json={"token": "actor-one"}).status_code, 200
            )
            self.assertEqual(c.get("/api/state").json()["assets"], [])
            d = {
                "kind": "term",
                "code": "test",
                "domain": "交易域",
                "name": "新增用户",
                "description": "当日注册",
                "owner": "张明",
            }
            key = c.post("/api/proposals", json=d).json()["id"]
            self.assertEqual(
                c.post("/api/review/" + key, json={"action": "approve"}).status_code,
                403,
            )
            r = c.post(
                "/api/review/" + key,
                json={"action": "approve"},
                headers={"Authorization": "Bearer actor-two"},
            )
            self.assertEqual(r.status_code, 200)
