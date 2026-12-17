"""Release, evidence, driver and gateway invariants tested with disposable data only."""

import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import app.main as service
from app import bootstrap, store
from dimension_collector import extract


class InitialTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "DB", Path(tmp) / "test.sqlite"))
        self.enterContext(patch.object(store, "DEMO", True))
        self.enterContext(patch.object(service, "DEMO", True))
        self.client = self.enterContext(
            TestClient(service.app, base_url="https://testserver")
        )
        self.package = self.client.get("/api/bootstrap/example").json()

    def post(self, path, body, status=200):
        r = self.client.post("/api/" + path, json=body)
        self.assertEqual(status, r.status_code, r.text[:400])
        return r.json()

    def submit(self):
        plan = self.post("bootstrap/preview", self.package)
        return self.post(
            "bootstrap/submit", {"bundle": self.package, "digest": plan["digest"]}
        )["id"]

    def approve(self, key, expected=200):
        return self.post("bootstrap/batches/" + key, {"action": "approve"}, expected)

    def ask(self, q):
        return self.post("agent/context", {"question": q})

    def health(self):
        return self.client.get("/api/bootstrap/health").json()

    def test_preview_repeat_and_context(self):
        key = self.submit()
        self.assertEqual(key, self.submit())
        self.assertEqual(self.health()["pending"], 1)
        self.assertEqual(self.ask("零售回款")["status"], "no_match")
        self.approve(key)
        self.approve(key, 409)
        self.assertEqual(self.post("bootstrap/preview", self.package)["changed"], 0)
        self.assertEqual(len(self.client.get("/api/bootstrap/batches").json()), 1)
        self.post("session", {"role": "agent"})
        r = self.ask("上周东区手机端的零售回款")
        self.assertEqual(r["status"], "matched")
        item = r["items"][0]
        self.assertEqual(item["knowledge"][0]["revision"], "2025.03")
        self.assertEqual(
            {d["members"][0]["code"] for d in item["dimension_context"]},
            {"EAST", "APP"},
        )
        self.assertNotIn("store_format", str(r))
        self.assertNotIn("SOUTH", str(r))
        self.assertEqual(self.ask("沿海区零售实收")["status"], "clarify")
        self.assertEqual(self.ask("移动端和官网零售实收")["status"], "clarify")
        self.assertNotIn("STORE", str(self.ask("零售回款")))
        self.assertIn("STORE", str(self.ask("实体店零售回款")))
        self.assertEqual(self.client.get("/api/bootstrap/batches").status_code, 403)
        self.post("session", {"role": "viewer"})
        self.assertNotIn("STORE", str(self.ask("实体店零售回款")))
        self.assertEqual(self.client.get("/api/bootstrap/health").status_code, 403)

    def test_atomic_failure_and_drift(self):
        key = self.submit()

        def fail(db, obj, name):
            if obj["kind"] == "term":
                raise RuntimeError("artificial failure")
            return store.publish(db, obj, name)

        with patch.object(bootstrap, "publish", fail), self.assertRaises(RuntimeError):
            self.approve(key)
        with store.connection() as db:
            self.assertIsNone(store.get(db, "assets", "retail.paid"))
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM dimension_values").fetchone()[0], 0
            )
        self.assertEqual(self.health()["pending"], 1)
        self.post("snapshots", self.package["snapshots"][0])
        self.approve(key, 409)
        self.post(
            "bootstrap/batches/" + key, {"action": "reject", "note": "来源已变更"}
        )
        self.approve(self.submit())
        self.assertEqual(self.ask("零售回款")["status"], "matched")
        self.package["snapshots"][0]["tables"][0]["description"] = "新口径"
        self.post("snapshots", self.package["snapshots"][0])
        self.assertEqual(self.ask("零售回款")["status"], "no_match")
        self.assertGreater(self.health()["invalidated_links"], 0)

    def test_update_members_and_expiration(self):
        self.approve(self.submit())
        self.package["knowledge"][0]["valid_until"] = "2000-01-01"
        self.package["dimensions"][0]["members"][0]["aliases"] = ["掌上端"]
        self.approve(self.submit())
        self.assertEqual(self.health()["inactive_knowledge"], 1)
        self.assertEqual(self.ask("零售回款")["status"], "no_match")
        self.assertNotIn("APP", str(self.ask("手机端零售实收")))
        self.assertIn("APP", str(self.ask("掌上端零售实收")))
        self.assertNotIn("2025.03", str(self.ask("掌上端零售实收")))
        self.package["knowledge"][0]["valid_from"] = "2001-01-01"
        self.post("bootstrap/preview", self.package, 422)

    def test_approval_and_scope(self):
        key = self.submit()
        with (
            patch.object(service, "DEMO", False),
            patch.object(
                service,
                "USERS",
                {
                    "陈明": {
                        "role": "admin",
                        "sha256": hashlib.sha256(b"one").hexdigest(),
                    },
                    "审阅": {
                        "role": "admin",
                        "sha256": hashlib.sha256(b"two").hexdigest(),
                    },
                },
            ),
        ):
            self.client.headers["Authorization"] = "Bearer one"
            self.approve(key, 403)
            self.client.headers["Authorization"] = "Bearer two"
            self.approve(key)
        del self.client.headers["Authorization"]
        self.client.put(
            "/api/roles/agent", json={"domains": [], "level": 1}
        ).raise_for_status()
        self.post("session", {"role": "agent"})
        self.assertEqual(self.ask("上周东区手机端的零售实收")["status"], "no_match")

    def test_conflicting_relation_is_not_an_authorization(self):
        pack = deepcopy(self.package)
        pack["dimensions"][0]["column"] = "region_code"
        self.post("bootstrap/preview", pack, 422)
        pack = deepcopy(self.package)
        pack["dimensions"].append({**pack["dimensions"][0], "code": "conflicting"})
        self.post("bootstrap/preview", pack, 422)
        self.approve(self.submit())
        self.post(
            "edges",
            {"label": "术语解释", "src": "retail.paid_policy", "dst": "pay_amount"},
            422,
        )
        self.assertEqual(self.ask("零售回款")["matched_count"], 1)

    def test_rule_and_input_guards(self):
        raw = {k: self.package[k] for k in ("name", "owner", "snapshots")}
        raw["snapshots"][0]["tables"][0]["columns"].append(
            {"name": "mobile_phone", "type": "varchar"}
        )
        found = self.post("bootstrap/discover", raw)
        self.assertEqual(len(found["metrics"]), 1)
        self.assertEqual(len(found["dimensions"]), 2)
        self.assertEqual(found["dimensions"][1]["lookup"]["label"], "region_name")
        self.assertNotIn("mobile_phone", str(found))
        self.post("bootstrap/preview", {**raw, "metrics": found["metrics"]}, 422)
        self.package["dimensions"][0]["column"] = "mobile_phone"
        self.post("bootstrap/preview", self.package, 422)
        self.package["dimensions"][0]["column"] = "channel"
        self.package["dimensions"][0]["members"].append({"name": "冲突", "code": "App"})
        self.post("bootstrap/preview", self.package, 422)

    def test_model_only_gets_schema_and_untrusted_output_is_bounded(self):
        key = "test-secret-0000"
        payload = [
            {
                "id": "1",
                "table": "retail.fact_sales",
                "field": "store_format",
                "type": "VARCHAR",
            }
        ]
        body = {
            "payload": payload,
            "provider": "internal",
            "model": "model-test",
            "key": key,
        }
        self.post("bootstrap/infer", body, 403)
        self.enterContext(patch.object(service, "DEMO", False))
        self.enterContext(
            patch.object(
                service,
                "USERS",
                {
                    "admin": {
                        "role": "admin",
                        "sha256": hashlib.sha256(b"one").hexdigest(),
                    }
                },
            )
        )
        self.client.headers["Authorization"] = "Bearer one"
        self.enterContext(
            patch.dict(
                os.environ,
                HUB_LLM_ENDPOINT="https://model.example/v1/chat/completions",
                HUB_LLM_PROVIDERS="internal",
            )
        )
        controls = self.client.get("/api/bootstrap/config").json()
        self.assertEqual([p["id"] for p in controls["providers"]], ["internal"])
        self.assertNotIn(key, str(controls))
        self.post("bootstrap/infer", {**body, "provider": "openai"}, 422)
        self.post(
            "bootstrap/infer",
            {**body, "payload": [{**payload[0], "rows": ["data"]}]},
            422,
        )

        def model(req):
            self.assertEqual(req.headers["Authorization"], "Bearer " + key)
            self.assertEqual(req.url.host, "model.example")
            self.assertNotIn(key, req.content.decode())
            self.assertEqual(
                json.loads(json.loads(req.content)["messages"][1]["content"]), payload
            )
            data = [
                {"id": "1", "name": "业态", "kind": "dimension", "aliases": ["店型"]},
                {"id": "1", "name": "错误度量", "kind": "metric"},
                {"id": "9", "name": "未知", "kind": "dimension"},
            ]
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {"message": {"content": json.dumps({"suggestions": data})}}
                    ]
                },
            )

        client = httpx.AsyncClient

        def factory(fn):
            return patch(
                "app.initialization.httpx.AsyncClient",
                lambda **kw: client(transport=httpx.MockTransport(fn), **kw),
            )

        with factory(model):
            result = self.post("bootstrap/infer", body)
        self.assertEqual(result["ignored"], 2)
        new = self.post(
            "bootstrap/enrich",
            {"bundle": self.package, "advice": result["suggestions"]},
        )
        self.assertEqual(new["dimensions"][0]["name"], "业态")
        self.assertEqual(new["metrics"], [])
        with factory(lambda _: httpx.Response(503, text=key)):
            self.assertNotIn(key, str(self.post("bootstrap/infer", body, 502)))

        def fail(_):
            raise httpx.ReadTimeout("timeout")

        with factory(fail):
            self.post("bootstrap/infer", body, 504)
        with store.connection() as db:
            audit = str(list(map(tuple, db.execute("SELECT * FROM events"))))
            self.assertNotIn(key, audit)
            self.assertIn("HTTP 504", audit)
            self.assertNotIn("store_format", audit)

    def test_collector_duplicate_missing_null_and_budget(self):
        copy = deepcopy(self.package)
        copy["snapshots"][0]["engine"] = "SQLite"
        pack = bootstrap.Bundle.model_validate(copy)
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
        ATTACH ':memory:' AS retail;
        CREATE TABLE retail.fact_sales(channel TEXT,region_code TEXT);
        CREATE TABLE retail.dim_region(region_code TEXT,region_name TEXT);
        INSERT INTO retail.fact_sales VALUES ('APP','EAST'),('APP','EAST'),('NEW','SOUTH');
        INSERT INTO retail.dim_region VALUES ('EAST','华东'),('SOUTH','华南');
        """)

        def collect(n=10):
            return extract(pack, "SQLite", db, ["admin"], n)

        out, stats = collect()
        self.assertEqual(stats, [("retail.channel", 2), ("retail.region", 2)])
        self.assertEqual(out.dimensions[1].members[0].name, "华东")
        self.assertIn("viewer", out.dimensions[0].members[0].roles)
        self.assertEqual(out.dimensions[0].members[1].roles, ["admin"])
        with self.assertRaises(ValueError):
            collect(1)
        for sql in (
            "INSERT INTO retail.dim_region VALUES ('SOUTH','重复')",
            "DELETE FROM retail.dim_region WHERE region_code='SOUTH'",
            "UPDATE retail.dim_region SET region_name=NULL",
        ):
            db.execute(sql)
            with self.assertRaises(ValueError):
                collect()
            db.rollback()
