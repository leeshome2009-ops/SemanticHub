"""Private-mode rehearsal using temporary, synthetic databases. Never connects to an external system."""

import hashlib
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


def verify(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def rehearsal(work):
    source = work / "synthetic.sqlite"
    with closing(sqlite3.connect(source)) as db:
        db.executescript("""
        CREATE TABLE fact_sales(paid_at DATETIME, channel TEXT, region_code TEXT, paid_amount DECIMAL);
        INSERT INTO fact_sales VALUES ('2025-03-03','APP','EAST',100),('2025-03-04','WEB','SOUTH',60);
        CREATE TABLE dim_region(region_code TEXT, region_name TEXT);
        INSERT INTO dim_region VALUES ('EAST','华东'),('SOUTH','华南');
        """)
    env = {
        "PATH": os.environ["PATH"],
        "HUB_CONNECTION": json.dumps({"database": str(source)}),
    }
    snap = work / "snapshot.json"
    subprocess.run(
        [
            sys.executable,
            "collector.py",
            "--source",
            "合成只读库",
            "--engine",
            "SQLite",
            "--schema",
            "main",
            "--domain",
            "交易域",
            "--table",
            "fact_sales",
            "--table",
            "dim_region",
            "--output",
            str(snap),
        ],
        cwd=ROOT,
        env=env,
        check=True,
    )
    pack = json.loads(
        (ROOT / "examples/initialization.json")
        .read_text(encoding="utf-8")
        .replace("retail.fact_sales", "main.fact_sales")
        .replace("retail.dim_region", "main.dim_region")
    )
    pack["snapshots"] = [json.loads(snap.read_text())]
    original = work / "original.json"
    original.write_text(json.dumps(pack))
    final = work / "full.json"
    subprocess.run(
        [
            sys.executable,
            "dimension_collector.py",
            "--input",
            str(original),
            "--engine",
            "SQLite",
            "--output",
            str(final),
        ],
        cwd=ROOT,
        env=env,
        check=True,
    )
    batch = json.loads(final.read_text())
    for dim in batch["dimensions"]:
        verify(len(dim["members"]) == 2, "dictionary count")
    keys = {
        name: secrets.token_urlsafe(32) for name in ("submitter", "reviewer", "agent")
    }
    users = {
        name: {
            "role": "agent" if name == "agent" else "admin",
            "sha256": hashlib.sha256(key.encode()).hexdigest(),
        }
        for name, key in keys.items()
    }
    with patch.dict(
        os.environ,
        HUB_DATABASE=str(work / "catalog.sqlite"),
        HUB_DEMO="0",
        HUB_LLM_PROVIDERS="",
        HUB_USERS=json.dumps(users),
        HUB_SESSION_KEY=secrets.token_hex(32),
    ):
        from app import main, store

        verify(
            store.DB == work / "catalog.sqlite" and not main.DEMO,
            "refusing to touch existing catalog",
        )
        with TestClient(main.app, base_url="https://testserver") as client:

            def call(who, path, body, expected=200, verb="POST"):
                response = client.request(
                    verb,
                    "/api/" + path,
                    headers={"Authorization": "Bearer " + keys[who]},
                    json=body,
                )
                verify(
                    response.status_code == expected,
                    path + " returned " + str(response.status_code),
                )
                return response.json()

            preview = call("submitter", "bootstrap/preview", batch)
            verify(preview["changed"] == 6, "plan mismatch")
            req = {"bundle": batch, "digest": preview["digest"]}
            submitted = call("submitter", "bootstrap/submit", req)
            verify(
                submitted == call("submitter", "bootstrap/submit", req), "idempotency"
            )
            route = "bootstrap/batches/" + submitted["id"]
            call("submitter", route, {"action": "approve"}, 403)
            call("reviewer", route, {"action": "approve"})
            verify(
                call("submitter", "bootstrap/preview", batch)["changed"] == 0,
                "repeated import",
            )

            def question():
                return call(
                    "agent", "agent/context", {"question": "上周东区手机端的零售回款"}
                )

            verify(question()["status"] == "no_match", "unauthorized asset")
            call(
                "reviewer",
                "roles/agent",
                {"domains": ["交易域"], "level": 1},
                verb="PUT",
            )
            result = question()
            verify(result["status"] == "matched", "expected one metric")
            hit = result["items"][0]
            verify(
                {m["code"] for d in hit["dimension_context"] for m in d["members"]}
                == {"EAST", "APP"},
                "member binding",
            )
            verify(hit["knowledge"][0]["revision"] == "2025.03", "reference")
            call("reviewer", "roles/agent", {"domains": [], "level": 1}, verb="PUT")
            verify(question()["status"] == "no_match", "revocation")
            print(
                "PASS · 6 assets · dual review · replay 0 · EAST + APP · agent denied / granted / revoked"
            )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        rehearsal(Path(folder))
