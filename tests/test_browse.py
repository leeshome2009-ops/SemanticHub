"""Read contract, permission boundaries, invalidation and WAL concurrency."""

import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import main, store


class BrowseTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "DB", Path(tmp) / "test.db"))
        self.enterContext(patch.object(store, "DEMO", True))
        self.enterContext(patch.object(main, "DEMO", True))
        self.client = self.enterContext(TestClient(main.app))

    def get(self, path, status=200):
        r = self.client.get("/api/" + path)
        self.assertEqual(status, r.status_code, r.text[:130])
        return r.json()

    def switch(self, role):
        self.assertEqual(
            self.client.post("/api/session", json={"role": role}).status_code, 200
        )

    def context(self, question):
        r = self.client.post("/api/agent/context", json={"question": question})
        self.assertEqual(r.status_code, 200)
        return r.json()

    def test_summary_paging_lazy_details_and_search(self):
        shell = self.get("state?view=shell")
        whole = self.get("state")
        self.assertFalse(shell["assets"] or shell["edges"])
        self.assertEqual(shell["total"], len(whole["assets"]))
        collected = []
        for i in range(0, shell["total"], 3):
            block = self.get(f"catalog?size=3&offset={i}")
            self.assertLessEqual(len(block["items"]), 3)
            for item in block["items"]:
                self.assertFalse(
                    {"columns", "evidence", "aliases", "formula"} & item.keys()
                )
                collected.append(item["code"])
        self.assertEqual(collected, [a["code"] for a in whole["assets"]])
        self.assertEqual(
            self.get("catalog?kind=metric&q=gMv")["items"][0]["code"], "pay_amount"
        )
        self.assertEqual(self.get("catalog?kind=table&q=gMv")["total"], 0)
        self.assertTrue(self.get("assets/dwd.payment")["asset"]["columns"])
        self.get("catalog?size=101", 422)
        self.get("graph?depth=3", 422)
        self.get("graph?size=51", 422)

    def test_high_degree_graph_all_pages_connected_and_filtered(self):
        raw = self.get("state")
        root = "pay_amount"
        one = [e for e in raw["edges"] if root in (e["src"], e["dst"])]
        adjacent = {k for e in one for k in (e["src"], e["dst"])}
        expected = {e["id"] for e in raw["edges"] if {e["src"], e["dst"]} & adjacent}
        seen = []
        for i in range(0, len(expected), 2):
            graph = self.get(f"graph?root={root}&depth=2&size=2&offset={i}")
            self.assertEqual(graph["more"], i + 2 < len(expected))
            self.assertLessEqual(len(graph["edges"]), 2)
            self.assertLessEqual(len(graph["assets"]), 5)
            self.assertFalse(any("columns" in a for a in graph["assets"]))
            reached = {root}
            for e in graph["connectors"] + graph["edges"]:
                self.assertTrue(reached.intersection([e["src"], e["dst"]]))
                reached.update([e["src"], e["dst"]])
            self.assertEqual(reached, {a["code"] for a in graph["assets"]})
            seen.extend(e["id"] for e in graph["edges"])
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(set(seen), expected)
        export = self.get(f"graph?root={root}&depth=2&size=2&export=true")
        self.assertEqual({e["id"] for e in export["edges"]}, expected)
        self.assertFalse(
            any(
                a["kind"] == "table"
                for a in self.get(f"graph?root={root}&depth=2&hidden=table")["assets"]
            )
        )

    def test_visibility_across_session_and_policy_change(self):
        with store.connection() as db:
            metric = store.get(db, "assets", "pay_amount")
            metric["evidence"] = "admin-only-evidence"
            store.put(db, "assets", "pay_amount", metric)
        self.assertIn("admin-only-evidence", str(self.get("state")))
        self.switch("viewer")
        for path in [
            "state",
            "state?view=shell",
            "state?view=sources",
            "assets/pay_amount",
            "graph?root=pay_amount&export=true",
            "catalog",
        ]:
            self.assertNotIn("admin-only-evidence", str(self.get(path)))
        self.get("state?view=audit", 403)
        self.get("state?view=init", 403)
        self.get("state?view=review", 403)
        with store.connection() as db:
            role = store.get(db, "roles", "viewer")
            role.update(domains=[])
            store.put(db, "roles", "viewer", role)
        self.assertEqual(self.get("catalog")["total"], 0)
        self.assertFalse(self.get("graph")["assets"])
        self.get("graph?root=pay_amount", 404)
        self.get("assets/pay_amount", 404)
        self.assertEqual(self.context("GMV")["status"], "no_match")
        self.switch("agent")
        for path in ["catalog", "assets/pay_amount", "graph", "state?view=shell"]:
            self.get(path, 403)

    def test_raw_write_invalidates_indexes_and_propagates_staleness(self):
        self.context("GMV")
        with sqlite3.connect(store.DB) as db:
            db.execute(
                "UPDATE assets SET payload=json_set(payload,'$.version',2) WHERE id='dwd.payment'"
            )
        self.assertTrue(self.get("assets/pay_amount")["asset"]["stale"])
        self.assertTrue(self.get("assets/pay_aov")["asset"]["stale"])
        self.assertEqual(self.context("GMV")["status"], "no_match")
        with sqlite3.connect(store.DB) as db:
            db.execute("DELETE FROM assets WHERE id='dwd.payment'")
        self.get("assets/pay_amount", 404)
        self.get("assets/pay_aov", 404)

    def test_wal_read_during_write_and_rollback(self):
        old = self.get("catalog")
        with store.connection(readonly=True) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM edges")
        with (
            ThreadPoolExecutor(4) as threads,
            self.assertRaisesRegex(RuntimeError, "abort"),
            store.connection() as db,
        ):
            db.execute("DELETE FROM assets")
            dirty = store.snapshot(db, store.get(db, "roles", "admin"))
            self.assertFalse(dirty.assets)
            readers = [threads.submit(self.get, "catalog") for _ in range(4)]
            for r in readers:
                self.assertEqual(r.result(timeout=3), old)
            raise RuntimeError("abort")
        self.assertEqual(self.get("catalog"), old)

    def test_no_rescan_for_warm_queries_or_audit_rows(self):
        self.get("catalog")
        original = store.read

        def counted(db, table):
            if table in ("assets", "edges"):
                raise AssertionError("unexpected full scan")
            return original(db, table)

        with patch.object(store, "read", counted):
            self.get("state?view=shell")
            self.get("graph?root=pay_amount")
            self.context("GMV")
            self.get("catalog?q=GMV")
            self.context("净支付金额")

    def test_default_root_and_ambiguous_names(self):
        with store.connection() as db:
            a = store.get(db, "assets", "pay_amount")
            store.put(
                db,
                "assets",
                "later",
                {
                    **a,
                    "name": "GMV",
                    "code": "later",
                    "aliases": [],
                    "updated": "2099-01-01T00:00:00Z",
                },
            )
        self.assertEqual(self.get("graph")["root"], "later")
        res = self.context("GMV")
        self.assertEqual(res["status"], "clarify")
        self.assertEqual(res["recommended"], "later")
        with store.connection() as db:
            store.put(
                db,
                "assets",
                "another",
                {**a, "name": "GMV", "code": "another", "aliases": []},
            )
        res = self.context("GMV")
        self.assertEqual(res["status"], "clarify")
        self.assertIsNone(res["recommended"])
        self.assertEqual(res["matched_count"], 3)

    def test_graph_query_is_applied_before_paging(self):
        hit = self.get("graph?root=dwd.payment&q=pay_amount&size=1")
        self.assertEqual(len(hit["edges"]), 1)
        self.assertIn("pay_amount", {a["code"] for a in hit["assets"]})
        result = self.get("graph?root=dwd.payment&q=trade_daily&depth=2")
        self.assertTrue(result["connectors"])
        export = self.get("graph?root=dwd.payment&q=trade_daily&depth=2&export=true")
        self.assertEqual(
            {e["id"] for e in export["edges"]},
            {e["id"] for e in result["edges"] + result["connectors"]},
        )
