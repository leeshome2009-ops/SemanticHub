"""Run a version-controlled set of natural-language questions with one identity."""

import argparse
import json
import os
import sys
from pathlib import Path

import httpx

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:3000")
    parser.add_argument("--cases", type=Path, default=Path("examples/questions.json"))
    options = parser.parse_args()
    token = os.environ.get("HUB_TOKEN")
    headers = {"Authorization": "Bearer " + token} if token else {}
    cases = json.loads(options.cases.read_text(encoding="utf-8"))
    failures = []
    with httpx.Client(base_url=options.url, headers=headers, timeout=20) as client:
        for i, case in enumerate(cases, 1):
            b = (
                client.post(
                    "/api/agent/context",
                    json={"question": case["question"], "limit": 20},
                )
                .raise_for_status()
                .json()
            )
            codes = {r["metric"]["code"] for r in b["items"]}
            fields = {
                v
                for r in b["items"]
                for group in r["referenced_fields"].values()
                for v in group
            }
            if (
                b["status"] != case["status"]
                or codes != set(case["codes"])
                or not set(case.get("fields", [])) <= fields
            ):
                failures.append(i)
                print("case", i, "unexpected", b["status"], sorted(codes))
    print(len(cases) - len(failures), "/", len(cases), "passed")
    sys.exit(1 if failures else 0)
