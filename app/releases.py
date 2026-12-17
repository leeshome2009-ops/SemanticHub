"""Executable releases are separate from metadata approvals. Always recheck after I/O."""

import json
import re
import time
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Annotated, Literal

from fastapi import HTTPException, Request
from pydantic import Field, model_validator

from . import bridge
from .bootstrap import Code, Role, Short, effective, fingerprint, norm, require
from .model import Contract
from .store import connection, get, now, put, uid, visibility

ID = Annotated[str, Field(pattern=r"^[0-9a-f]{20}$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
IDENT = r"[A-Za-z_][A-Za-z_0-9]{0,62}"
AGG = re.compile(
    rf"\s*(SUM|COUNT)\s*\(\s*(?:(DISTINCT)\s+)?({IDENT})\s*\)\s*",
    re.IGNORECASE | re.ASCII,
)
PREDICATE = re.compile(rf"\s*({IDENT})\s*=\s*'([^'\\\r\n]{{1,100}})'\s*")
NOT_ALLOWED = "无权调用该发布或请求超出授权范围"


class Period(Contract):
    start: date
    end_exclusive: date

    @model_validator(mode="after")
    def valid(self):
        require(
            0 < (self.end_exclusive - self.start).days <= 93,
            "时间范围应为 1 至 93 天，结束日期不包含在内",
        )
        return self


class Candidate(Period):
    metric: Code
    fingerprint: Digest
    expected: str = Field(pattern=r"^-?\d{1,40}(?:\.\d{1,30})?$")
    reference: Short
    audience: list[Role] = Field(min_length=1, max_length=4)
    max_days: int = Field(ge=1, le=93)
    restore_of: ID | None = None


class Decision(Contract):
    action: Literal["approve", "reject", "withdraw"]
    note: str = Field(min_length=1, max_length=240)


class Query(Period):
    metric: Code
    release: ID
    group_by: list[Code] = Field(default=[], max_length=3)
    filters: dict[Code, list[Short]] = Field(default={}, max_length=8)


def manifest(s, code):
    metric = s.assets.get(code)
    require(
        metric and metric["kind"] == "metric" and not metric["stale"],
        "指标不可用或上游待复核",
        409,
    )
    require(
        len(metric["sources"]) == 1,
        "仅接受一个已审核事实表，可将复杂关联封装为受控视图",
    )
    table = s.assets[metric["sources"][0]]
    require(
        table["kind"] == "table" and re.fullmatch(rf"{IDENT}[.]{IDENT}", table["code"]),
        "请绑定 schema.table 格式的事实表",
    )
    require(
        table["engine"] in ("PostgreSQL", "MySQL", "StarRocks"), "执行端尚未支持该引擎"
    )
    fields = {c["name"]: c["type"] for c in table["columns"]}
    clock = metric.get("time_field", "")
    require(
        re.fullmatch(IDENT, clock)
        and re.match("date|timestamp", fields.get(clock, ""), re.IGNORECASE),
        "需指定日期或本地时间列",
    )
    parsed = AGG.fullmatch(metric["formula"])
    require(parsed, "仅支持 SUM(列)、COUNT(列)、COUNT(DISTINCT 列)")
    op, distinct, measure = parsed.groups()
    op = op.upper()
    require(
        measure in fields and (not distinct or op == "COUNT"),
        "聚合字段或去重方式不受支持",
    )
    if op == "SUM":
        require(
            re.match(
                r"^(decimal|numeric|bigint|smallint|tinyint|int|uint|float|double|real|number)",
                fields[measure],
                re.IGNORECASE,
            ),
            "求和需使用数值列",
        )
    fixed = None
    if metric.get("filters"):
        match = PREDICATE.fullmatch(metric["filters"])
        require(match and match[1] in fields, "固定过滤条件仅支持单列等于字符串常量")
        fixed = {"column": match[1], "value": match[2]}
    dimensions = {}
    evidence = []
    versions = {code: metric["version"], table["code"]: table["version"]}
    for a in sorted(s.assets.values(), key=lambda x: x["code"]):
        if code not in a.get("targets", {}):
            continue
        require(
            not a["stale"] and a["targets"][code] == metric["version"],
            "关联维度或业务知识版本过期，请在原批次中复核",
            409,
        )
        versions[a["code"]] = a["version"]
        if a.get("reference"):
            require(effective(a), "引用制度已过期或尚未生效", 409)
            evidence.append({"code": a["code"], "name": a["name"], **a["reference"]})
        if a.get("path"):
            col = a["path"]["column"]
            require(
                a["path"]["fact"] == table["code"]
                and col in fields
                and re.fullmatch(IDENT, col),
                "维度未绑定到当前事实表",
            )
            require(a["member_count"] > 0, "请先维护维度成员与角色权限 · " + a["name"])
            versions.update(a["bindings"])
            dimensions[a["code"]] = {
                "name": a["name"],
                "column": col,
                "members": a["member_count"],
                "digest": a["member_digest"],
            }
    require(
        len(dimensions) <= 8
        and len({d["column"] for d in dimensions.values()}) == len(dimensions),
        "最多支持八个不重复的维度字段",
    )
    require(
        set(metric.get("dimensions", [])) <= {d["name"] for d in dimensions.values()},
        "存在未通过初始化批次绑定的分析维度",
    )
    plan = {
        "origin": table["origin"],
        "engine": table["engine"],
        "table": table["code"],
        "aggregate": "COUNT_DISTINCT" if distinct else op,
        "measure": measure,
        "time_column": clock,
        "predicate": fixed,
        "dimensions": {k: d["column"] for k, d in dimensions.items()},
    }
    result = {
        "metric": code,
        "version": metric["version"],
        "name": metric["name"],
        "definition": metric["description"],
        "formula": metric["formula"],
        "unit": metric["unit"],
        "domain": metric["domain"],
        "grain": metric["grain"],
        "plan": plan,
        "dimensions": dimensions,
        "versions": versions,
        "evidence": evidence,
    }
    return {**result, "fingerprint": fingerprint(result)}


def head(s, code):
    return get(s.db, "release_heads", code) or {"generation": 0, "active": None}


def ensure_current(s, record):
    # A new restrictive dependency may be invisible to the caller. Check against
    # the complete catalog, without disclosing any hidden object on failure.
    catalog = s
    if not s.admin:
        catalog = SimpleNamespace(
            assets=visibility(s.db, get(s.db, "roles", "admin"))[0]
        )
    try:
        current = manifest(catalog, record["spec"]["metric"])
    except HTTPException:
        current = None
    require(
        current == record["manifest"],
        "指标或依赖已变更，请重新对账",
        409,
    )


def members(s, definition):
    result = {}
    for k, d in definition["dimensions"].items():
        items = [
            json.loads(r[0])
            for r in s.db.execute(
                "SELECT payload FROM dimension_values WHERE asset=? AND version=?",
                (k, definition["versions"][k]),
            )
        ]
        items.sort(key=lambda m: norm(m["code"]))
        require(fingerprint(items) == d["digest"], "维度成员内容与发布指纹不一致", 409)
        result[k] = items
    return result


def policy(s, definition, audience):
    codes = members(s, definition)
    limits = {k: {m["code"] for m in values} for k, values in codes.items()}
    require(
        not (s.id == "agent" and not s.demo and len(s.callers) < 2),
        "服务调用需要经过验证的最终用户身份",
        403,
    )
    for name, role in s.callers:
        require(role in audience, NOT_ALLOWED, 403)
        if role != "admin":
            for k, values in codes.items():
                limits[k] &= {m["code"] for m in values if role in m["roles"]}
        if not s.demo:
            grant = s.users[name].get("queries", {}).get(definition["metric"])
            require(
                isinstance(grant, dict) and set(grant) <= limits.keys(),
                NOT_ALLOWED,
                403,
            )
            for k, permitted in grant.items():
                require(
                    isinstance(permitted, list)
                    and all(isinstance(v, str) for v in permitted),
                    NOT_ALLOWED,
                    403,
                )
                limits[k].intersection_update(permitted)
    require(all(limits.values()), NOT_ALLOWED, 403)
    return {k: sorted(v) for k, v in limits.items()}


def allowed(s, metric, release=None):
    key = head(s, metric)["active"]
    require(
        key and (not release or release == key),
        "无有效发布或版本已切换，请重新获取执行契约",
        409,
    )
    record = get(s.db, "releases", key)
    require(
        record and record["status"] == "active" and metric in s.assets, NOT_ALLOWED, 403
    )
    definition = record["manifest"]
    require(set(definition["versions"]) <= s.assets.keys(), NOT_ALLOWED, 403)
    ensure_current(s, record)
    return record, policy(s, definition, record["spec"]["audience"])


def contract(s, metric):
    record, scope = allowed(s, metric)
    d = record["manifest"]
    return {
        "release": record["id"],
        "metric": metric,
        "name": d["name"],
        "definition": d["definition"],
        "version": d["version"],
        "unit": d["unit"],
        "fingerprint": d["fingerprint"],
        "max_days": record["spec"]["max_days"],
        "engine": record["engine"],
        "dimensions": {
            k: {"name": d["dimensions"][k]["name"], "allowed": values}
            for k, values in scope.items()
        },
    }


def attach(s, result):
    for item in result["items"]:
        try:
            cap = contract(s, item["metric"]["code"])
            for d in cap["dimensions"].values():
                d["allowed_count"] = len(d.pop("allowed"))
            item["execution"] = cap
        except HTTPException:
            item["execution"] = None
    return result


def ticket(s, record, trace, q=None):
    d = record["manifest"]
    spec = record["spec"]
    if not q and not s.demo:
        require(
            s.users[s.name].get("queries", {}).get(d["metric"]) == {},
            "对账需显式授予该指标完整范围权限",
            403,
        )
    scope = (
        policy(s, d, spec["audience"])
        if q
        else {
            k: sorted(m["code"] for m in values) for k, values in members(s, d).items()
        }
    )
    if q:
        require(
            set(q.group_by) <= scope.keys() and len(set(q.group_by)) == len(q.group_by),
            "分组维度不可用",
        )
        for k, values in q.filters.items():
            require(
                k in scope
                and 1 <= len(values) <= 20
                and len(set(values)) == len(values)
                and set(values) <= set(scope[k]),
                NOT_ALLOWED,
                403,
            )
    period = q.model_dump(mode="json") if q else spec
    require(
        (
            date.fromisoformat(period["end_exclusive"])
            - date.fromisoformat(period["start"])
        ).days
        <= spec["max_days"],
        "超过发布允许的最大天数",
    )
    return {
        "trace": trace,
        "release": record["id"],
        "demo": s.demo,
        "principal": fingerprint(s.callers),
        "source_hash": record.get("source_hash", ""),
        "plan": d["plan"],
        "scope": scope,
        "max_days": spec["max_days"],
        "probe": not q,
        "start": period["start"],
        "end_exclusive": period["end_exclusive"],
        "filters": q.filters if q else {},
        "group_by": q.group_by if q else [],
    }


def proof(response, spec):
    rows = response["rows"]
    require(
        len(rows) == 1
        and rows[0]["value"] is not None
        and Decimal(rows[0]["value"]) == Decimal(spec["expected"]),
        "基准值不一致或结果为空，请核对权威报表、数据水位和成员范围",
        409,
    )


def validate_request(s, b):
    spec = b.model_dump(mode="json")
    spec["audience"] = sorted(set(b.audience))
    current = manifest(s, b.metric)
    require(b.fingerprint == current["fingerprint"], "口径已变化，请刷新", 409)
    base = head(s, b.metric)
    if b.restore_of:
        prev = get(s.db, "releases", b.restore_of)
        require(
            prev and prev["status"] in ("superseded", "withdrawn"),
            "回退来源不可用",
            409,
        )
        require(
            {**prev["spec"], "restore_of": b.restore_of} == spec
            and prev["manifest"] == current,
            "回退需保持原始版本、授权及对账条件。依赖变化时请按新版本发布",
            409,
        )
    return {"spec": spec, "manifest": current, "base": base}


def pending(s, key):
    record = get(s.db, "releases", key)
    require(record and record["status"] == "pending", "发布申请已处理或不存在", 409)
    require(
        record["base"] == head(s, record["spec"]["metric"]),
        "生效版本已切换，请退回重提",
        409,
    )
    require(s.demo or record["author"] != s.name, "请另一位管理员复核", 403)
    ensure_current(s, record)
    return record


def audit(s, trace, action, metric, release, outcome, start, **extra):
    row = {
        "trace": trace,
        "at": now(),
        "actor": s.name,
        "subject": s.callers[-1][0],
        "action": action,
        "metric": metric,
        "release": release,
        "outcome": outcome,
        "elapsed_ms": int((time.monotonic() - start) * 1000),
        **extra,
    }
    put(s.db, "execution_events", trace, row)
    s.record(action, f"{metric} · {outcome} · {trace}")


def install(app, scope):
    @asynccontextmanager
    async def transaction(req, admin=True):
        async with req.app.state.write_lock:
            with connection() as db:
                s = scope(db, req)
                require(not admin or s.admin, NOT_ALLOWED, 403)
                yield s

    @app.get("/api/releases")
    async def listing(req: Request):
        async with transaction(req) as s:
            candidates = []
            for m in s.assets.values():
                if m["kind"] != "metric":
                    continue
                try:
                    candidates.append(manifest(s, m["code"]))
                except HTTPException as error:
                    candidates.append(
                        {
                            "metric": m["code"],
                            "name": m["name"],
                            "version": m["version"],
                            "reason": error.detail,
                        }
                    )
            history = []
            for row in s.db.execute(
                """SELECT payload FROM releases WHERE json_extract(payload,'$.status') IN ('pending','active')
                OR rowid IN (SELECT rowid FROM releases ORDER BY rowid DESC LIMIT 200) ORDER BY rowid DESC"""
            ):
                v = json.loads(row[0])
                try:
                    ensure_current(s, v)
                    v["valid"] = True
                except HTTPException:
                    v["valid"] = False
                history.append(v)
            return {
                "configured": bool(bridge.settings()),
                "candidates": candidates,
                "records": history,
                "events": [
                    json.loads(r[0])
                    for r in s.db.execute(
                        "SELECT payload FROM execution_events ORDER BY rowid DESC LIMIT 50"
                    )
                ],
            }

    @app.get("/api/agent/releases/{metric}")
    async def capabilities(metric: str, req: Request):
        async with transaction(req, False) as s:
            return contract(s, metric)

    async def perform(req, b, action, key="", note=""):
        trace = uid()
        started = time.monotonic()
        query = action == "受控查询"
        code = b.metric if b else ""
        if query:
            key = b.release
        try:
            async with transaction(req, not query) as s:
                if query:
                    record, _ = allowed(s, b.metric, b.release)
                elif b:
                    info = validate_request(s, b)
                    record = {
                        **info,
                        "id": uid(),
                        "created": now(),
                        "status": "pending",
                        "author": s.name,
                    }
                else:
                    record = pending(s, key)
                key = record["id"]
                code = record["spec"]["metric"]
                request = ticket(s, record, trace, b if query else None)
            # Never keep a catalog transaction open during JDBC or network waits.
            response = await bridge.execute(request)
            async with transaction(req, not query) as s:
                if query:
                    active, _ = allowed(s, code, key)
                    require(
                        ticket(s, active, trace, b) == request,
                        "执行中授权或版本发生变化，结果已丢弃",
                        409,
                    )
                    result = {
                        "release": key,
                        "metric": code,
                        "version": record["manifest"]["version"],
                        "trace": trace,
                        "unit": record["manifest"]["unit"],
                        "start": request["start"],
                        "end_exclusive": request["end_exclusive"],
                        "group_by": b.group_by,
                        "filters": b.filters,
                        "scope": request["scope"],
                        "engine": response["engine"],
                        "rows": response["rows"],
                        "sql_hash": response["sql_hash"],
                        "fingerprint": record["manifest"]["fingerprint"],
                    }
                else:
                    proof(response, record["spec"])
                    if b:
                        require(
                            validate_request(s, b) == info, "对账期间目录发生变化", 409
                        )
                        prior = s.db.execute(
                            """SELECT payload FROM releases WHERE
                          json_extract(payload,'$.status')='pending' AND json_extract(payload,'$.spec.metric')=?""",
                            (code,),
                        ).fetchone()
                        if prior:
                            old = json.loads(prior[0])
                            require(
                                old["spec"] == record["spec"]
                                and old["author"] == s.name
                                and old["base"] == record["base"]
                                and old["source_hash"] == response["source_hash"],
                                "该指标已有待复核申请",
                                409,
                            )
                            audit(
                                s,
                                trace,
                                action,
                                code,
                                old["id"],
                                "deduplicated",
                                started,
                            )
                            return old
                        record.update(
                            source_hash=response["source_hash"],
                            engine=response["engine"],
                            sql_hash=response["sql_hash"],
                        )
                    else:
                        require(
                            pending(s, key) == record
                            and request == ticket(s, record, trace)
                            and response["sql_hash"] == record["sql_hash"],
                            "复核条件已变化",
                            409,
                        )
                        current = record["base"]
                        if current["active"]:
                            old = get(s.db, "releases", current["active"])
                            old.update(status="superseded", retired=now())
                            put(s.db, "releases", old["id"], old)
                        record.update(
                            status="active",
                            reviewer=s.name,
                            note=note,
                            activated=now(),
                            generation=current["generation"] + 1,
                        )
                        put(
                            s.db,
                            "release_heads",
                            code,
                            {"active": key, "generation": record["generation"]},
                        )
                    put(s.db, "releases", key, record)
                    result = record
                audit(
                    s,
                    trace,
                    action,
                    code,
                    key,
                    "ok",
                    started,
                    sql_hash=response["sql_hash"],
                    source_hash=response["source_hash"],
                    rows=len(response["rows"]),
                    result_hash=fingerprint(response["rows"]),
                    request_hash=fingerprint(request),
                )
                return result
        except HTTPException as exc:
            async with transaction(req, not query) as s:
                audit(s, trace, action, code, key, str(exc.status_code), started)
            raise HTTPException(
                exc.status_code, exc.detail, headers={"X-Trace-Id": trace}
            ) from None

    @app.post("/api/releases")
    async def submit(req: Request, b: Candidate):
        return await perform(req, b, "发布对账")

    @app.post("/api/releases/{key}")
    async def decide(req: Request, key: ID, b: Decision):
        if b.action == "approve":
            return await perform(req, None, "执行发布", key, b.note)
        async with transaction(req) as s:
            row = get(s.db, "releases", key)
            require(row, "记录不存在", 404)
            code = row["spec"]["metric"]
            if b.action == "withdraw":
                current = head(s, code)
                require(
                    current["active"] == key and row["status"] == "active",
                    "生效版本已变化",
                    409,
                )
                put(
                    s.db,
                    "release_heads",
                    code,
                    {"active": None, "generation": current["generation"] + 1},
                )
                row.update(
                    status="withdrawn",
                    retired=now(),
                    withdrawn_by=s.name,
                    withdrawal_note=b.note,
                )
            else:
                require(row["status"] == "pending", "申请已处理", 409)
                row.update(
                    status="rejected", reviewer=s.name, note=b.note, retired=now()
                )
            put(s.db, "releases", key, row)
            audit(
                s,
                uid(),
                "紧急停用" if b.action == "withdraw" else "退回发布",
                code,
                key,
                "ok",
                time.monotonic(),
            )
            return row

    @app.post("/api/agent/query")
    async def query(req: Request, b: Query):
        return await perform(req, b, "受控查询")
