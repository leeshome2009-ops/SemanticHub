"""SemanticHub service. UI and external Agent clients use the same policy checks."""

import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from xml.etree.ElementTree import ParseError

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlglot.errors import SqlglotError

from . import bootstrap, initialization, releases
from .analysis import attribute, context
from .binding import fields
from .extract import parse
from .model import (
    Attribution,
    Contract,
    Definition,
    Edge,
    Extract,
    Query,
    Review,
    Role,
    Snapshot,
)
from .store import (
    DEMO,
    connection,
    get,
    log,
    now,
    publish,
    put,
    read,
    setup,
    uid,
    visibility,
)

KEY = os.environ.get("HUB_SESSION_KEY", "").encode() or secrets.token_bytes(32)
USERS = json.loads(os.environ.get("HUB_USERS", "{}"))
DEMO_NAMES = {"admin": "陈明", "editor": "李文博", "viewer": "许佳", "agent": "Agent"}


@asynccontextmanager
async def lifespan(app):
    if not DEMO and not USERS:
        raise RuntimeError("请配置 HUB_USERS 或运行演示模式")
    app.state.write_lock = asyncio.Lock()
    setup()
    yield


app = FastAPI(
    title="语义资产平台",
    version="1.1",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)


def check(test, msg="没有该操作权限", status=403):
    if not test:
        raise HTTPException(status, msg)


def require(cond, msg):
    check(cond, msg, 422)


@app.exception_handler(RequestValidationError)
async def validation(req, exc):
    e = exc.errors()[0]
    return JSONResponse(
        {"detail": ".".join(map(str, e["loc"][1:])) + " " + e["msg"]}, 422
    )


@app.middleware("http")
async def guard(req: Request, call_next):
    if req.method not in ("GET", "HEAD") and (
        req.headers.get("sec-fetch-site") == "cross-site"
        or req.headers.get("content-type", "").split(";")[0] != "application/json"
    ):
        return JSONResponse({"detail": "请使用同源 JSON 请求"}, 403)
    length = req.headers.get("content-length", "0")
    if len(length) > 18 or not length.isascii() or not length.isdecimal():
        return JSONResponse({"detail": "请求长度无效"}, 400)
    if int(length) > 8_000_000:
        return JSONResponse({"detail": "单次请求请控制在 8MB 以内"}, 413)
    if req.method in {"POST", "PUT", "PATCH"} and (
        "content-length" not in req.headers or "transfer-encoding" in req.headers
    ):
        return JSONResponse({"detail": "请提供请求体长度"}, 411)
    r = await call_next(req)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'"
    )
    if req.url.path.startswith("/api"):
        r.headers["Cache-Control"] = "no-store"
    return r


def session_token(name, role):
    payload = base64.urlsafe_b64encode(
        json.dumps([name, role, int(time.time())]).encode()
    ).decode()
    return payload + "." + hmac.new(KEY, payload.encode(), hashlib.sha256).hexdigest()


def from_token(token):
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    for name, u in USERS.items():
        if hmac.compare_digest(token_hash, u["sha256"]):
            return name, u["role"]
    raise HTTPException(401, "访问令牌无效")


def principal(req):
    auth = req.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        return from_token(auth[7:])
    cookie = req.cookies.get("hub", "")
    if "." in cookie:
        payload, sig = cookie.split(".", 1)
        if hmac.compare_digest(
            hmac.new(KEY, payload.encode(), hashlib.sha256).hexdigest(), sig
        ):
            name, role, issued = json.loads(base64.urlsafe_b64decode(payload))
            if time.time() - issued < 28800 and (
                DEMO or USERS.get(name, {}).get("role") == role
            ):
                return name, role
    if DEMO:
        return DEMO_NAMES["admin"], "admin"
    raise HTTPException(401, "请先登录")


class SessionBody(Contract):
    role: str = ""
    token: str = ""


@app.post("/api/session")
def login(b: SessionBody, response: Response):
    if DEMO:
        require(b.role in DEMO_NAMES, "未知身份")
        name, role = DEMO_NAMES[b.role], b.role
    else:
        name, role = from_token(b.token)
    response.set_cookie(
        "hub",
        session_token(name, role),
        httponly=True,
        secure=not DEMO,
        samesite="strict",
        max_age=28800,
    )
    return {"ok": True}


@app.delete("/api/session")
def logout(response: Response):
    response.delete_cookie("hub")
    return {"ok": True}


class Scope:
    def __init__(self, db, req):
        self.db = db
        self.name, self.id = principal(req)
        self.role = get(db, "roles", self.id)
        check(self.role)
        self.demo = DEMO
        self.users = USERS
        self.callers = [(self.name, self.id)]
        if self.id == "agent" and not DEMO and "X-Hub-Subject" in req.headers:
            name, role = from_token(req.headers["X-Hub-Subject"])
            check(role in ("viewer", "editor"), "需要业务用户身份")
            self.callers.append((name, role))
            subject = get(db, "roles", role)
            left, right = set(self.role["domains"]), set(subject["domains"])
            domains = right if "*" in left else left if "*" in right else left & right
            self.role = {
                **self.role,
                "level": min(self.role["level"], subject["level"]),
                "domains": sorted(domains),
            }
        self.admin = self.id == "admin"
        self.editor = self.id in ("admin", "editor")
        self.assets, self.edges = visibility(db, self.role)

    def allows(self, a):
        return a["level"] <= self.role["level"] and (
            "*" in self.role["domains"] or a["domain"] in self.role["domains"]
        )

    def record(self, action, target):
        log(self.db, self.name, action, target)

    def visible_proposal(self, p):
        a = p["asset"]
        return (
            self.editor
            and self.allows(a)
            and all(k in self.assets for k in a["sources"])
            and (a["version"] == 0 or a["code"] in self.assets)
        )


async def scope(req: Request):
    # A connection belongs to exactly one request. FastAPI may run the endpoint
    # on a different worker thread from dependency setup or teardown.
    async with req.app.state.write_lock:
        with connection() as db:
            yield Scope(db, req)


S = Depends(scope, scope="function")

releases.install(app, Scope)


@app.get("/api/bootstrap/config")
def bootstrap_config(s: Scope = S):
    check(s.admin)
    return initialization.settings(DEMO)


@app.get("/api/bootstrap/example")
def bootstrap_example(s: Scope = S):
    check(s.admin)
    return json.loads(
        (
            Path(__file__).resolve().parents[1] / "examples/initialization.json"
        ).read_text(encoding="utf-8")
    )


@app.post("/api/bootstrap/discover")
def bootstrap_discover(b: bootstrap.Bundle, s: Scope = S):
    check(s.admin)
    return initialization.suggestions(b)


@app.post("/api/bootstrap/enrich")
def bootstrap_enrich(b: initialization.Enrichment, s: Scope = S):
    check(s.admin)
    return initialization.suggestions(b.bundle, b.advice)


@app.post("/api/bootstrap/infer")
async def bootstrap_infer(req: Request, b: initialization.Inference):
    # No SQLite transaction or application catalog lock across external I/O.
    actor, role = principal(req)
    check(role == "admin" and not DEMO, "仅私有模式的管理员可使用模型服务")
    check(
        req.url.scheme == "https"
        or (req.client and req.client.host in ("127.0.0.1", "::1")),
        "请使用 HTTPS",
    )
    started = time.perf_counter()
    status = 200
    try:
        return await initialization.infer(b)
    except HTTPException as error:
        status = error.status_code
        raise
    finally:
        provider = b.provider if b.provider in initialization.providers() else "blocked"
        elapsed = int((time.perf_counter() - started) * 1000)
        async with req.app.state.write_lock:
            with connection() as db:
                log(
                    db,
                    actor,
                    "初始化辅助",
                    f"{provider} · {len(b.payload)} 个字段 · HTTP {status} · {elapsed}ms",
                )


@app.get("/api/bootstrap/health")
def bootstrap_health(s: Scope = S):
    check(s.admin)
    assets = list(s.assets.values())
    return {
        "pending": s.db.execute(
            "SELECT COUNT(*) FROM imports WHERE json_extract(payload,'$.status')='pending'"
        ).fetchone()[0],
        "stale_assets": sum(bool(x.get("stale")) for x in assets),
        "inactive_knowledge": sum(
            bool(x.get("reference")) and not bootstrap.effective(x) for x in assets
        ),
        "unbound_dimensions": sum(
            bool(x.get("path")) and not x.get("targets") for x in assets
        ),
        "invalidated_links": sum(
            s.assets.get(k, {}).get("version") != v
            or s.assets.get(k, {}).get("stale", False)
            for x in assets
            for k, v in x.get("targets", {}).items()
        ),
    }


@app.post("/api/bootstrap/preview")
def bootstrap_preview(b: bootstrap.Bundle, s: Scope = S):
    check(s.admin)
    return bootstrap.plan(b, s)[0]


@app.post("/api/bootstrap/submit")
def bootstrap_submit(b: bootstrap.Submission, s: Scope = S):
    check(s.admin)
    return bootstrap.submit(b, s)


@app.get("/api/bootstrap/batches")
def batches(s: Scope = S):
    check(s.admin)
    return [
        dict(row)
        for row in s.db.execute("""SELECT id,json_extract(payload,'$.name') AS name,
           json_extract(payload,'$.author') AS author,json_extract(payload,'$.status') AS status,
           json_extract(payload,'$.changed') AS changed,json_extract(payload,'$.created') AS created
           FROM imports ORDER BY rowid DESC LIMIT 100""")
    ]


@app.get("/api/bootstrap/batches/{key}")
def batch_detail(key: str, s: Scope = S):
    check(s.admin)
    row = get(s.db, "imports", key)
    check(row, "批次不存在", 404)
    return row


@app.post("/api/bootstrap/batches/{key}")
def batch_decision(key: str, b: bootstrap.Decision, s: Scope = S):
    check(s.admin)
    return bootstrap.decide(key, b, s, DEMO)


@app.get("/api/state")
def state(s: Scope = S):
    check(s.id != "agent", "服务身份请使用 Agent API")
    return {
        "user": s.name,
        "role": s.role,
        "demo": DEMO,
        "downloadable": bool(DEMO and s.admin and release.is_file()),
        "assets": [
            a if s.editor else {k: v for k, v in a.items() if k != "evidence"}
            for a in s.assets.values()
        ],
        "edges": s.edges,
        "proposals": [p for p in read(s.db, "proposals") if s.visible_proposal(p)]
        if s.editor
        else [],
        "roles": read(s.db, "roles") if s.admin else [],
        "events": [
            dict(row)
            for row in s.db.execute(
                "SELECT * FROM events ORDER BY rowid DESC LIMIT 200"
            )
        ]
        if s.admin
        else [],
    }


@app.get("/api/history/{code}")
def history(code: str, s: Scope = S):
    check(s.admin)
    return [a for a in read(s.db, "history") if a["code"] == code]


@app.post("/api/snapshots")
def snapshot(b: Snapshot, s: Scope = S):
    check(s.admin)
    changed = 0
    for table in b.tables:
        prior = s.assets.get(table.code)
        check(
            not prior
            or (
                prior["kind"] == "table"
                and prior["origin"] == b.source
                and prior["engine"] == b.engine
            ),
            "编码已被其他来源占用，请加库名或来源前缀",
            409,
        )
        check(
            not any(
                k != table.code and k.lower() == table.code.lower() for k in s.assets
            ),
            "忽略大小写后编码重复",
            409,
        )
        a = dict(
            **table.model_dump(),
            kind="table",
            engine=b.engine,
            domain=b.domain,
            level=b.level,
            origin=b.source,
            aliases=[],
        )
        if prior and all(prior.get(k) == v for k, v in a.items()):
            continue
        publish(
            s.db,
            {**a, "version": prior["version"] if prior else 0, "owner": s.name},
            s.name,
        )
        changed += 1
    s.record("同步元数据", f"{b.source} · {changed} 张表变更")
    return {"changed": changed, "total": len(b.tables)}


@app.post("/api/extract")
def extract(b: Extract, s: Scope = S):
    check(s.editor)
    try:
        result = parse(b, s.assets)
    except ValueError as err:
        raise HTTPException(422, "请检查静态查询或元数据格式。" + str(err)[:110])
    except (SyntaxError, ParseError, SqlglotError, RecursionError, TypeError):
        raise HTTPException(422, "解析失败，请检查 SQL、Python 或报表导出文件格式")
    s.record("逆向解析", f"{b.name} · {len(result['candidates'])} 项")
    return result


def validate(s, a):
    check(s.allows(a))
    prior = s.assets.get(a["code"])
    check(not (prior and prior.get("managed_by")), "请使用原初始化批次更新该资产", 409)
    if a["version"]:
        check(
            prior and prior["version"] == a["version"] and prior["kind"] == a["kind"],
            "版本已更新，请从最新版本编辑",
            409,
        )
    else:
        check(
            not any(
                k["code"].casefold() == a["code"].casefold()
                for k in read(s.db, "assets")
            ),
            "资产编码不可用",
            409,
        )
    require(a["code"] not in a["sources"], "不能依赖自身")

    def parents(k, seen):
        require(k != a["code"], "指标存在循环依赖")
        if k in seen:
            return
        seen.add(k)
        for key in s.assets[k].get("sources", []):
            parents(key, seen)

    for k in a["sources"]:
        base = s.assets.get(k)
        require(
            base and base["kind"] in ("table", "metric") and not base["stale"],
            "来源不可用，请先复核上游",
        )
        require(base["level"] <= a["level"], "安全等级不能低于上游资产")
        parents(k, set())
    try:
        fields(a, s.assets)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {k: s.assets[k]["version"] for k in a["sources"]}


@app.post("/api/proposals")
def propose(b: Definition, s: Scope = S):
    check(s.editor)
    a = b.model_dump()
    bindings = validate(s, a)
    check(
        not any(
            p["asset"]["code"].casefold() == b.code.casefold()
            and p["status"] == "pending"
            for p in read(s.db, "proposals")
        ),
        "已存在同编码的待审核申请",
        409,
    )
    k = uid()
    put(
        s.db,
        "proposals",
        k,
        {
            "id": k,
            "asset": a,
            "bindings": bindings,
            "status": "pending",
            "author": s.name,
            "created": now(),
        },
    )
    s.record("提交审核", b.name)
    return {"id": k}


def register_usage(s, a):
    """Report/service registration is an explicit part of the approval."""
    if not a.get("register_usage"):
        return None
    engine, sep, title = a["origin"].partition(" · ")
    kinds = {
        "帆软": ("report", "报表引用"),
        "FineReport": ("report", "报表引用"),
        "SmartBI": ("report", "报表引用"),
        "FineBI": ("dataset", "数据集引用"),
        "SmartBI业务主题": ("topic", "主题引用"),
        "SQL": ("service", "服务引用"),
        "Python": ("service", "服务引用"),
    }
    require(
        a["kind"] == "metric" and sep and title and engine in kinds, "来源格式不正确"
    )
    kind, label = kinds[engine]
    refs = [
        r
        for r in s.assets.values()
        if r["kind"] == kind
        and r["name"] == title
        and r["domain"] == a["domain"]
        and r["level"] == a["level"]
        and r["origin"] == engine
    ]
    require(len(refs) <= 1, "来源资产重名，请在图谱中手动关联")
    if refs:
        key = refs[0]["code"]
    else:
        key = kind + "_" + uid()[:12]
        publish(
            s.db,
            {
                "name": title,
                "code": key,
                "kind": kind,
                "level": a["level"],
                "domain": a["domain"],
                "version": 0,
                "origin": engine,
                "owner": a["owner"],
                "aliases": [],
                "description": f"逆向解析的{engine}来源，随指标口径一同审核登记。",
            },
            s.name,
        )
        s.record("登记逆向来源", title)
    if not any(e["src"] == a["code"] and e["dst"] == key for e in s.edges):
        edge_id = uid()
        put(
            s.db,
            "edges",
            edge_id,
            {
                "id": edge_id,
                "src": a["code"],
                "dst": key,
                "label": label,
                "note": "逆向解析时确认的引用关系"
                + (
                    " · " + a["provenance"]["dataset"]
                    if (a.get("provenance") or {}).get("dataset")
                    else ""
                ),
            },
        )
    return key


@app.post("/api/review/{key}")
def review(key: str, b: Review, s: Scope = S):
    check(s.admin)
    p = get(s.db, "proposals", key)
    check(p and p["status"] == "pending", "审核任务不存在或已处理", 409)
    a = p["asset"]
    if b.action == "approve":
        check(DEMO or p["author"] != s.name, "请由其他管理员复核发布")
        check(validate(s, a) == p["bindings"], "来源已变化，请退回并重新提交", 409)
        register_usage(s, a)
        publish(s.db, dict(**a, bindings=p["bindings"]), s.name)
    else:
        require(b.note, "请填写退回原因")
    p.update(
        status="published" if b.action == "approve" else "rejected",
        reviewer=s.name,
        note=b.note,
        reviewed=now(),
    )
    put(s.db, "proposals", key, p)
    s.record("审核发布" if b.action == "approve" else "退回申请", a["name"])
    return {"ok": True}


@app.post("/api/edges")
def add_edge(b: Edge, s: Scope = S):
    check(s.admin)
    require(b.src in s.assets and b.dst in s.assets, "节点不可用")
    left, right = s.assets[b.src], s.assets[b.dst]
    require(
        not (left.get("managed_by") and b.label in ("术语解释", "分析维度")),
        "请使用初始化批次维护受管关联",
    )
    pairs = {
        "分析维度": ("dimension", "metric"),
        "报表引用": ("metric", "report"),
        "服务引用": ("metric", "service"),
        "数据集引用": ("metric", "dataset"),
        "主题引用": ("metric", "topic"),
        "术语解释": ("term", "metric"),
        "计算因子": ("metric", "metric"),
        "影响因素": ("metric", "metric"),
        "派生计算": ("metric", "metric"),
    }
    require(
        b.label not in pairs or pairs[b.label] == (left["kind"], right["kind"]),
        "关系与节点类型不一致",
    )
    require(b.label != "派生计算", "请在目标指标中维护上游来源")
    check(
        not any({e["src"], e["dst"]} == {b.src, b.dst} for e in s.edges),
        "两个节点已有关系",
        409,
    )
    k = uid()
    put(s.db, "edges", k, dict(id=k, **b.model_dump()))
    s.record("新建关系", left["name"] + " → " + right["name"])
    return {"id": k}


@app.delete("/api/edges/{key}")
def delete_edge(key: str, s: Scope = S):
    check(s.admin)
    e = get(s.db, "edges", key)
    require(e, "自动关系请通过变更指标口径维护")
    s.db.execute("DELETE FROM edges WHERE id=?", (key,))
    s.record("移除关系", e["src"] + " → " + e["dst"])
    return {"ok": True}


@app.put("/api/roles/{key}")
def permissions(key: str, b: Role, s: Scope = S):
    check(s.admin)
    role = get(s.db, "roles", key)
    require(role and key != "admin", "不允许修改管理员范围")
    role.update(b.model_dump())
    put(s.db, "roles", key, role)
    s.record(
        "修改授权",
        role["name"]
        + " · L"
        + str(b.level)
        + " · "
        + ("、".join(b.domains) or "无业务域"),
    )
    return role


@app.post("/api/agent/context")
def lookup(b: Query, s: Scope = S):
    result = releases.attach(s, bootstrap.augment(context(b, s.assets, s.edges), s))
    s.record(
        "Agent 检索",
        result["status"]
        + " · "
        + ", ".join(i["metric"]["code"] for i in result["items"]),
    )
    return result


@app.post("/api/agent/attribution")
def analyze(b: Attribution, s: Scope = S):
    try:
        result = attribute(b, s.assets, s.edges)
    except ValueError as e:
        raise HTTPException(422, str(e))
    s.record("归因分析", b.code + " · " + b.dimension)
    return result


release = Path(__file__).resolve().parents[1] / "runtime" / "SemanticHub.zip"


@app.get("/api/demo-release")
def download(s: Scope = S):
    check(DEMO and s.admin and release.is_file(), "未提供演示发布包", 404)
    return FileResponse(
        release, filename="SemanticHub.zip", media_type="application/zip"
    )


static = Path(__file__).resolve().parents[1] / "ui" / "dist"
if static.is_dir():
    app.mount("/", StaticFiles(directory=static, html=True), name="ui")
