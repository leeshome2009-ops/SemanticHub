"""Rehearse release management over actual Java HTTP. Optional disposable PostgreSQL cluster."""

import argparse
import hashlib
import json
import os
import secrets
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
JAR = ROOT / "semantic-runtime/target/semantic-runtime-2.0.0-SNAPSHOT.jar"


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def verify(test, reason):
    if not test:
        raise RuntimeError(reason)


@contextmanager
def postgres(work, bindings, package):
    import psycopg
    from psycopg import sql

    from app.bootstrap import Bundle
    from collector import collect
    from dimension_collector import extract

    bindir = Path(os.environ["PG_BINDIR"]).resolve()
    db = work / "postgres"
    pgport = port()
    admin = secrets.token_urlsafe(32)
    readonly = secrets.token_urlsafe(32)
    pw = work / "pgpw"
    pw.write_text(admin + "\n")
    pw.chmod(0o600)
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C"}

    def run(tool, *args):
        subprocess.run(
            [str(bindir / tool), "-D", str(db), *args],
            check=True,
            env=env,
            stdout=subprocess.DEVNULL,
            timeout=45,
        )

    run(
        "initdb",
        "--no-locale",
        "--encoding=UTF8",
        "-U",
        "postgres",
        "--pwfile=" + str(pw),
        "--auth-host=scram-sha-256",
        "--auth-local=scram-sha-256",
    )
    run(
        "pg_ctl",
        "-o",
        f"-h 127.0.0.1 -p {pgport} -k {work}",
        "-l",
        str(work / "postgres.log"),
        "start",
        "-w",
    )
    try:
        args = {
            "host": "127.0.0.1",
            "port": pgport,
            "dbname": "postgres",
            "connect_timeout": 4,
        }
        with psycopg.connect(**args, user="postgres", password=admin) as c:
            c.execute(
                sql.SQL("CREATE ROLE hub_reader LOGIN PASSWORD {}").format(
                    sql.Literal(readonly)
                )
            )
            c.execute("""CREATE SCHEMA retail;
            CREATE TABLE retail.fact_sales(paid_at timestamp,paid_amount numeric(18,2),channel text,region_code text);
            INSERT INTO retail.fact_sales VALUES ('2025-03-03',100,'APP','EAST'),('2025-03-04',60,'WEB','SOUTH'),
                ('2025-03-05',20,'STORE','EAST'),('2025-03-10',40,'APP','EAST');
            CREATE TABLE retail.dim_region(region_code text,region_name text);
            INSERT INTO retail.dim_region VALUES ('EAST','华东'),('SOUTH','华南');
            GRANT USAGE ON SCHEMA retail TO hub_reader;
            GRANT SELECT ON ALL TABLES IN SCHEMA retail TO hub_reader;""")
        with psycopg.connect(**args, user="hub_reader", password=readonly) as c:
            total, can_write = (
                c.execute("""SELECT SUM(paid_amount),has_table_privilege('retail.fact_sales','INSERT')
              FROM retail.fact_sales WHERE paid_at>='2025-03-03' AND paid_at<'2025-03-10'""").fetchone()
            )
            verify(total == 180 and not can_write, "reference data or privilege")
            snap = package["snapshots"][0]
            snap.update(engine="PostgreSQL", tables=collect("PostgreSQL", c, "retail"))
            pack, counts = extract(
                Bundle.model_validate(package), "PostgreSQL", c, ["admin"]
            )
            verify(
                counts == [("retail.channel", 3), ("retail.region", 2)],
                "dictionary extraction",
            )
            package.update(pack.model_dump(mode="json"))
        bindings.update(
            HUB_V2_SOURCES=str(ROOT / "examples/execution-sources.json"),
            HUB_JDBC_RETAIL_URL=f"jdbc:postgresql://127.0.0.1:{pgport}/postgres?sslmode=disable",
            HUB_JDBC_RETAIL_USER="hub_reader",
            HUB_JDBC_RETAIL_PASSWORD=readonly,
        )
        print(
            "PostgreSQL · schema and dictionary collected · read-only grant · reference 180.00",
            flush=True,
        )
        yield
    finally:
        run("pg_ctl", "stop", "-m", "fast", "-w")


@contextmanager
def java(work, bindings, base):
    verify(JAR.exists(), "Build Java module first")
    with (work / "java.log").open("w") as log:
        proc = subprocess.Popen(
            ["java", "-jar", str(JAR)], env=bindings, cwd=work, stdout=log, stderr=log
        )
        try:
            with httpx.Client(base_url=base, trust_env=False, timeout=2) as raw:
                for _ in range(120):
                    if proc.poll() is not None:
                        raise RuntimeError("Java startup failed")
                    try:
                        response = raw.get("/v2/metrics")
                        verify(
                            response.status_code
                            == (401 if bindings.get("HUB_V2_DEMO") else 404),
                            "demo isolation",
                        )
                        break
                    except httpx.TransportError:
                        time.sleep(0.25)
                else:
                    raise RuntimeError("Java timeout")
                forged = raw.post(
                    "/internal/semantic",
                    content=b"{}",
                    headers={
                        "X-Hub-Mac": "invalid",
                        "Content-Type": "application/octet-stream",
                    },
                )
                verify(forged.status_code == 401, "invalid signature")
            yield
        finally:
            proc.terminate()
            proc.wait(timeout=15)


def scenario(client, package, tokens, private):
    def call(path, body=None, who="submitter", status=200, verb=None, delegate=False):
        headers = {"Authorization": "Bearer " + tokens[who]}
        if delegate:
            headers["X-Hub-Subject"] = tokens["analyst"]
        res = client.request(
            verb or ("POST" if body is not None else "GET"),
            "/api/" + path,
            json=body,
            headers=headers,
        )
        verify(
            res.status_code == status,
            f"{path} expected {status}, got {res.status_code} {res.text[:180]}",
        )
        return res.json()

    plan = call("bootstrap/preview", package)
    batch = call("bootstrap/submit", {"bundle": package, "digest": plan["digest"]})
    call("bootstrap/batches/" + batch["id"], {"action": "approve"}, "reviewer")
    if private:
        for role in ("agent", "viewer"):
            call("roles/" + role, {"domains": ["交易域"], "level": 1}, verb="PUT")
    code = "retail.paid"
    definition = next(x for x in call("releases")["candidates"] if x["metric"] == code)
    dates = {"start": "2025-03-03", "end_exclusive": "2025-03-10"}
    spec = {
        "metric": code,
        **dates,
        "fingerprint": definition["fingerprint"],
        "expected": "180.00",
        "reference": "合成零售日报",
        "max_days": 31,
        "audience": ["admin", "viewer", "agent"],
    }
    call("releases", {**spec, "expected": "179"}, status=409)

    def publish(payload):
        candidate = call("releases", payload)
        verify(candidate["id"] == call("releases", payload)["id"], "pending dedup")
        action = {"action": "approve", "note": "已核对合成报表"}
        if private:
            call("releases/" + candidate["id"], action, status=403)
        active = call("releases/" + candidate["id"], action, "reviewer")
        verify(active["status"] == "active", "activation")
        return active["id"]

    first = publish(spec)

    def query(release, **extra):
        return {"metric": code, "release": release, **dates, **extra}

    grouped = call("agent/query", query(first, group_by=["retail.region"]))
    verify(
        {row["values"][0]: Decimal(row["value"]) for row in grouped["rows"]}
        == {"EAST": 120, "SOUTH": 60},
        "region totals",
    )
    verify(grouped["engine"] == ("PostgreSQL" if private else "H2"), "execution engine")
    call(
        "agent/query", query(first, filters={"retail.channel": ["unknown"]}), status=403
    )
    call("agent/query", query(first, end_exclusive="2025-03-12"), status=422)
    if private:
        call("agent/query", query(first), "bot", 403)
        result = call("agent/query", query(first), "bot", delegate=True)
        verify(Decimal(result["rows"][0]["value"]) == 100, "un-grouped delegation")
        call(
            "agent/query",
            query(first, filters={"retail.channel": ["WEB"]}),
            "bot",
            403,
            delegate=True,
        )
        context = call(
            "agent/context", {"question": "官网零售回款"}, "bot", delegate=True
        )
        verify(
            context["items"][0]["execution"]["release"] == first
            and "WEB" not in str(context),
            "context intersection",
        )
        call("roles/viewer", {"domains": [], "level": 1}, verb="PUT")
        call("agent/query", query(first), "bot", 403, delegate=True)
    second = publish({**spec, "max_days": 14})
    call("agent/query", query(first), status=409)
    restored = publish({**spec, "restore_of": first})
    verify(len({first, second, restored}) == 3, "unique release on rollback")
    call("agent/query", query(second), status=409)
    verify(
        Decimal(call("agent/query", query(restored))["rows"][0]["value"]) == 180,
        "restored result",
    )
    call("releases/" + restored, {"action": "withdraw", "note": "停用演练"})
    call("agent/query", query(restored), status=409)
    print(
        grouped["engine"],
        "PASS · mismatch blocked · 120/60 · scope · supersede · rollback · withdraw",
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--postgres", action="store_true")
    private = parser.parse_args().postgres
    from contextlib import ExitStack

    with ExitStack() as stack:
        work = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        p = port()
        endpoint = f"http://127.0.0.1:{p}"
        key = secrets.token_urlsafe(40)
        tokens = {
            n: secrets.token_urlsafe(32)
            for n in ("submitter", "reviewer", "analyst", "bot")
        }
        users = {
            n: {
                "role": {"bot": "agent", "analyst": "viewer"}.get(n, "admin"),
                "sha256": hashlib.sha256(v.encode()).hexdigest(),
                "queries": {
                    "retail.paid": {"retail.channel": ["APP", "STORE"]}
                    if n == "bot"
                    else {}
                },
            }
            for n, v in tokens.items()
        }
        env = {"PATH": os.environ["PATH"], "SERVER_PORT": str(p), "HUB_BRIDGE_KEY": key}
        package = json.loads((ROOT / "examples/initialization.json").read_text())
        stack.enter_context(
            patch.dict(
                os.environ,
                HUB_DEMO="0" if private else "1",
                HUB_BRIDGE_URL=endpoint,
                HUB_BRIDGE_KEY=key,
                HUB_DATABASE=str(work / "catalog.sqlite"),
                HUB_USERS=json.dumps(users),
                HUB_SESSION_KEY=secrets.token_hex(32),
            )
        )
        if private:
            stack.enter_context(postgres(work, env, package))
        else:
            env.update(HUB_V2_DEMO="true", HUB_V2_TOKEN=secrets.token_urlsafe(32))
        stack.enter_context(java(work, env, endpoint))
        from app import main as service
        from app import store

        verify(store.DB == work / "catalog.sqlite", "refusing to touch existing data")
        with TestClient(service.app, base_url="https://testserver") as client:
            scenario(client, package, tokens, private)


if __name__ == "__main__":
    main()
