"""Release invalidation, least privilege and transport. All data is disposable."""

import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app import bridge, main, store


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "DB", Path(tmp) / "demo.sqlite"))
        self.enterContext(patch.object(store, "DEMO", True))
        self.enterContext(patch.object(main, "DEMO", True))
        self.client = self.enterContext(
            TestClient(main.app, base_url="https://testserver")
        )
        package = self.client.get("/api/bootstrap/example").json()
        plan = self.post("bootstrap/preview", package)
        batch = self.post(
            "bootstrap/submit", {"bundle": package, "digest": plan["digest"]}
        )
        self.post("bootstrap/batches/" + batch["id"], {"action": "approve"})
        code = "retail.paid"
        definition = next(
            x for x in self.listing()["candidates"] if x["metric"] == code
        )
        self.spec = {
            "metric": code,
            "fingerprint": definition["fingerprint"],
            "start": "2025-03-03",
            "end_exclusive": "2025-03-10",
            "expected": "180",
            "reference": "合成日报",
            "max_days": 31,
            "audience": ["admin", "viewer"],
        }
        self.response = {
            "rows": [{"values": [], "value": "180.00"}],
            "source_hash": "a" * 64,
            "sql_hash": "b" * 64,
            "engine": "H2",
        }

    def listing(self):
        r = self.client.get("/api/releases")
        self.assertEqual(r.status_code, 200)
        return r.json()

    def post(self, path, body, status=200):
        r = self.client.post("/api/" + path, json=body)
        self.assertEqual(r.status_code, status, r.text[:350])
        return r.json()

    def activate(self):
        with patch.object(bridge, "execute", return_value=self.response):
            candidate = self.post("releases", self.spec)
            self.post(
                "releases/" + candidate["id"], {"action": "approve", "note": "复核通过"}
            )
        return {
            "metric": self.spec["metric"],
            "release": candidate["id"],
            "start": self.spec["start"],
            "end_exclusive": self.spec["end_exclusive"],
        }

    def test_scoped_totals_and_filter_omission(self):
        q = self.activate()
        self.post("session", {"role": "viewer"})
        self.assertEqual(self.client.get("/api/releases").status_code, 403)
        with patch.object(bridge, "execute", return_value=self.response) as execute:
            self.post("agent/query", q)
            self.assertNotIn(
                "STORE", execute.call_args.args[0]["scope"]["retail.channel"]
            )
            self.post(
                "agent/query", {**q, "filters": {"retail.channel": ["STORE"]}}, 403
            )
            self.post("agent/query", {**q, "sql": "SELECT 1"}, 422)
            self.assertEqual(execute.call_count, 1)

    def test_changed_during_io_is_audited_and_discarded(self):
        q = self.activate()

        async def change(request):
            with store.connection() as db:
                row = store.get(db, "assets", q["metric"])
                row["version"] += 1
                store.put(db, "assets", q["metric"], row)
            return self.response

        with patch.object(bridge, "execute", side_effect=change):
            r = self.client.post("/api/agent/query", json=q)
        self.assertEqual(r.status_code, 409)
        self.assertNotIn("rows", r.json())
        listing = self.listing()
        self.assertEqual(r.headers["X-Trace-Id"], listing["events"][0]["trace"])
        self.assertFalse(listing["records"][0]["valid"])
        self.assertIsNone(
            self.post("agent/context", {"question": "零售回款", "code": q["metric"]})[
                "items"
            ][0]["execution"]
        )

    def test_new_restricted_dependency_cannot_be_ignored(self):
        q = self.activate()
        with store.connection() as db:
            dim = store.get(db, "assets", "retail.channel")
            dim.update(level=3, code="restricted.new")
            store.put(db, "assets", dim["code"], dim)
        self.post("session", {"role": "viewer"})
        with patch.object(bridge, "execute") as execute:
            self.post("agent/query", q, 409)
            execute.assert_not_called()

    def test_signature_and_endpoint_required(self):
        with patch.dict(
            os.environ,
            HUB_BRIDGE_URL="http://executor",
            HUB_BRIDGE_KEY=secrets.token_urlsafe(40),
        ):
            self.post("releases", self.spec, 503)
        original = httpx.AsyncClient

        def unsigned(*args, **kwargs):
            return original(
                *args,
                transport=httpx.MockTransport(
                    lambda req: httpx.Response(200, json=self.response)
                ),
                **kwargs,
            )

        with (
            patch.dict(
                os.environ,
                HUB_BRIDGE_URL="https://executor",
                HUB_BRIDGE_KEY=secrets.token_urlsafe(40),
            ),
            patch.object(httpx, "AsyncClient", unsigned),
        ):
            self.post("releases", self.spec, 502)
        self.assertFalse(self.listing()["records"])
