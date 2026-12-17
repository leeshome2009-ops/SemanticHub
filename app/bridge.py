"""Authenticated, bounded transport for the isolated Java query executor."""

import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException

from .bootstrap import require

LIMIT = 256000
SLOTS = asyncio.Semaphore(8)


def settings():
    base = os.getenv("HUB_BRIDGE_URL", "").rstrip("/")
    key = os.getenv("HUB_BRIDGE_KEY", "")
    u = urlsplit(base)
    if (
        re.fullmatch("[a-zA-Z0-9_-]{43,128}", key)
        and u.hostname
        and u.username is None
        and not u.query
        and not u.fragment
        and not u.path
        and (
            u.scheme == "https"
            or u.scheme == "http"
            and u.hostname in ("127.0.0.1", "::1")
        )
    ):
        return base + "/internal/semantic", key.encode("ascii")
    return None


def mac(key, direction, raw):
    return hmac.new(
        key, b"SemanticHub-v1/" + direction + b"\n" + raw, hashlib.sha256
    ).hexdigest()


async def execute(ticket):
    config = settings()
    require(config, "尚未配置 Java 查询服务，请检查 HUB_BRIDGE_URL 与独立签名密钥", 503)
    url, key = config
    nonce = secrets.token_hex(16)
    raw = json.dumps(
        {**ticket, "nonce": nonce, "issued": int(time.time())},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    require(len(raw) <= LIMIT, "查询范围过大，请缩小维度字典", 413)
    headers = {
        "Content-Type": "application/octet-stream",
        "X-Hub-Mac": mac(key, b"request", raw),
    }
    try:
        async with (
            asyncio.timeout(14),
            SLOTS,
            httpx.AsyncClient(
                follow_redirects=False, trust_env=False, timeout=12
            ) as client,client.stream("POST", url, content=raw, headers=headers) as res
        ):
            if res.status_code != 200:
                status, msg = {
                    401: (503, "请检查执行器密钥、部署模式与时钟同步"),
                    403: (403, "执行器未批准此来源、字段或条件"),
                    409: (409, "执行器绑定发生变化或请求重复，请重新验证"),
                    413: (413, "结果或字典过大，请缩小查询范围"),
                    422: (422, "日期超出可用水位或时间预算"),
                    429: (429, "执行器繁忙，请稍后重试"),
                }.get(
                    res.status_code,
                    (502, "执行器不可用或查询失败，请核对只读数据源和字段"),
                )
                raise HTTPException(status, msg)
            data = bytearray()
            async for chunk in res.aiter_bytes():
                data.extend(chunk)
                require(len(data) <= LIMIT, "执行器响应超过预算", 502)
            require(
                hmac.compare_digest(
                    mac(key, b"response", data), res.headers.get("X-Hub-Mac", "")
                ),
                "执行器响应验签失败",
                502,
            )
            result = json.loads(data)
            if (
                result["nonce"] != nonce
                or not re.fullmatch("[0-9a-f]{64}", result["source_hash"])
                or ticket["source_hash"]
                and result["source_hash"] != ticket["source_hash"]
                or result["engine"]
                != ("H2" if ticket["demo"] else ticket["plan"]["engine"])
                or not re.fullmatch("[0-9a-f]{64}", result["sql_hash"])
                or not isinstance(result["rows"], list)
                or len(result["rows"]) > 100
            ):
                raise ValueError()
            for row in result["rows"]:
                if not isinstance(row["values"], list) or len(row["values"]) != len(
                    ticket["group_by"]
                ):
                    raise ValueError()
                if row["value"] is not None and not re.fullmatch(
                    r"-?\d{1,80}(?:\.\d{1,80})?", row["value"]
                ):
                    raise ValueError()
                for k, v in zip(ticket["group_by"], row["values"], strict=True):
                    if v not in ticket["filters"].get(k, ticket["scope"][k]):
                        raise ValueError()
            return result
    except (TimeoutError, httpx.TimeoutException):
        raise HTTPException(504, "查询超时，未返回部分结果") from None
    except (httpx.HTTPError, TypeError, KeyError, ValueError):
        raise HTTPException(502, "无法验证执行器响应") from None
