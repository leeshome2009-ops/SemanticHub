"""Start the isolated Java demo and compare real HTTP answers with the SQLite reference."""

import json
import os
import secrets
import socket
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
JAR = ROOT / "semantic-runtime/target/semantic-runtime-2.0.0-SNAPSHOT.jar"


def post(client, route, **body):
    return client.post(route, json=body).raise_for_status().json()


def check(client, expected):
    def execute(intent):
        plan = post(client, "plans", intent_ref=intent["intent_ref"])
        response = (
            client.post(
                "runs",
                json={"plan_ref": plan["plan_ref"]},
                headers={"Idempotency-Key": secrets.token_hex(8)},
            )
            .raise_for_status()
            .json()
        )
        replay = client.get("runs/" + response["result_ref"]).raise_for_status().json()
        if response != replay:
            raise ValueError("Saved result differs from the initial response")
        return response

    for question, key in [
        ("GMV", "gross"),
        ("成功退款额", "refund_flow"),
        ("净支付金额", "net_flow"),
        ("支付人数", "distinct_buyers"),
        ("每单支付金额", "per_order"),
    ]:
        answer = execute(post(client, "resolve", question="上周" + question))
        if float(answer["rows"][0]["value"]) != expected[key]:
            raise ValueError(key)
    clarify = post(client, "resolve", question="上周扣除退款的 GMV 是多少？")
    answer = execute(
        post(
            client,
            "confirm",
            confirmation_ref=clarify["confirmation_ref"],
            choice="flow",
        )
    )
    if float(answer["rows"][0]["value"]) != expected["net_flow"]:
        raise ValueError("Unexpected net flow")
    trace = client.get("traces/" + answer["trace_id"]).raise_for_status().json()
    print(json.dumps({"result": answer, "trace": trace}, ensure_ascii=False, indent=2))


def main():
    if not JAR.exists():
        raise SystemExit("Build semantic-runtime with mvn clean package first.")
    db = sqlite3.connect(":memory:")
    try:
        cases = db.execute(
            (ROOT / "docs/verification/trade.sql").read_text(encoding="utf-8")
        )
        expected = {}
        for key, target, actual in cases:
            if target != actual:
                raise ValueError(key)
            expected[key] = actual
    finally:
        db.close()

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    token = secrets.token_hex(32)
    env = {k: os.environ[k] for k in ("PATH", "JAVA_HOME", "LANG") if k in os.environ}
    env.update(HUB_V2_DEMO="true", HUB_V2_TOKEN=token)
    with (
        tempfile.TemporaryDirectory() as tmp,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}/v2/",
            headers={"Authorization": "Bearer " + token},
            timeout=5,
            trust_env=False,
        ) as client,
    ):
        proc = subprocess.Popen(
            [
                "java",
                "-jar",
                str(JAR),
                f"--server.port={port}",
                "--spring.main.banner-mode=off",
                "--logging.level.root=ERROR",
            ],
            env=env,
            cwd=tmp,
        )
        try:
            for _ in range(120):
                if proc.poll() is not None:
                    raise RuntimeError("Demo failed to start")
                try:
                    client.get("metrics").raise_for_status()
                    break
                except httpx.ConnectError:
                    time.sleep(0.25)
            else:
                raise RuntimeError("Java demo startup timeout")
            check(client, expected)
        finally:
            proc.terminate()
            proc.wait(timeout=30)


if __name__ == "__main__":
    main()
