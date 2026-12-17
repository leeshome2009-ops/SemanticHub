import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

DB = Path(os.environ.get("HUB_DATABASE", "runtime/catalog.sqlite3"))
DEMO = os.environ.get("HUB_DEMO") == "1"


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def encode(o):
    return json.dumps(o, ensure_ascii=False, allow_nan=False)


def uid():
    return secrets.token_hex(10)


@contextmanager
def connection():
    db = sqlite3.connect(DB, timeout=10, check_same_thread=False)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


def log(db, actor, action, target):
    db.execute("INSERT INTO events VALUES(?,?,?,?)", (now(), actor, action, target))


def read(db, table):
    return [
        json.loads(row[0])
        for row in db.execute(f"SELECT payload FROM {table} ORDER BY rowid DESC")
    ]


def put(db, table, key, data):
    db.execute(
        f"INSERT INTO {table} VALUES(?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
        (key, encode(data)),
    )


def get(db, table, key):
    row = db.execute(f"SELECT payload FROM {table} WHERE id=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def publish(db, a, actor):
    a = {**a, "updated": now(), "version": a["version"] + 1}
    put(db, "assets", a["code"], a)
    put(db, "history", uid(), {**a, "publisher": actor})
    return a


def setup():
    DB.parent.mkdir(exist_ok=True, parents=True)
    with connection() as db:
        if db.execute("PRAGMA user_version").fetchone()[0] > 3:
            raise RuntimeError("目录数据库版本高于当前程序，请检查发布版本")
        db.execute("PRAGMA user_version=3")
        for table in (
            "assets",
            "edges",
            "proposals",
            "roles",
            "history",
            "settings",
            "imports",
            "releases",
            "release_heads",
            "execution_events",
        ):
            db.execute(
                f"CREATE TABLE IF NOT EXISTS {table}(id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )
        db.execute(
            "CREATE TABLE IF NOT EXISTS events(at TEXT, actor TEXT, action TEXT, target TEXT)"
        )
        db.execute("""CREATE TABLE IF NOT EXISTS dimension_values(
            asset TEXT, version INTEGER, code TEXT, payload TEXT NOT NULL, PRIMARY KEY(asset,version,code))""")
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS release_pending
            ON releases(json_extract(payload,'$.spec.metric')) WHERE json_extract(payload,'$.status')='pending'""")
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS release_active
            ON releases(json_extract(payload,'$.spec.metric')) WHERE json_extract(payload,'$.status')='active'""")
        existing = get(db, "settings", "mode")
        if existing and existing["demo"] != DEMO:
            raise RuntimeError("演示库与正式库必须隔离，请指定新的 HUB_DATABASE")
        if not existing:
            put(db, "settings", "mode", {"demo": DEMO})
            for k, name, lvl, domains in [
                ("admin", "平台管理员", 3, ["*"]),
                ("editor", "数据开发", 2, ["*"] if DEMO else []),
                ("viewer", "业务分析师", 1, ["交易域", "用户域"] if DEMO else []),
                ("agent", "Agent 服务", 1, ["交易域"] if DEMO else []),
            ]:
                put(
                    db,
                    "roles",
                    k,
                    {"id": k, "name": name, "level": lvl, "domains": domains},
                )
            if DEMO:
                from .seed import populate

                populate(db)


def visibility(db, role):
    """Use a fixed point: never expose derived metrics with inaccessible inputs."""
    assets = {
        a["code"]: a
        for a in read(db, "assets")
        if a["level"] <= role["level"]
        and ("*" in role["domains"] or a["domain"] in role["domains"])
    }
    while True:
        remove = [
            k
            for k, a in assets.items()
            if not set(a.get("sources", [])) <= assets.keys()
        ]
        if not remove:
            break
        for k in remove:
            assets.pop(k)
    for a in assets.values():
        a["stale"] = any(
            assets[k]["version"] != v for k, v in a.get("bindings", {}).items()
        )
    while True:
        changed = False
        for a in assets.values():
            if not a["stale"] and any(assets[k]["stale"] for k in a.get("sources", [])):
                a["stale"] = True
                changed = True
        if not changed:
            break
    edges = [e for e in read(db, "edges") if e["src"] in assets and e["dst"] in assets]
    for k, a in assets.items():
        for target, version in a.get("targets", {}).items():
            if (
                target in assets
                and assets[target]["version"] == version
                and not a["stale"]
            ):
                edges.append(
                    {
                        "id": f"{k}:target:{target}",
                        "src": k,
                        "dst": target,
                        "auto": True,
                        "label": "分析维度" if a["kind"] == "dimension" else "术语解释",
                        "note": "初始化批次确认的关联",
                    }
                )
        for s in a.get("sources", []):
            edges.append(
                {
                    "id": f"{s}:{k}",
                    "src": s,
                    "dst": k,
                    "label": "数据来源" if assets[s]["kind"] == "table" else "派生计算",
                    "auto": True,
                    "note": "由指标口径自动维护",
                }
            )
    return assets, edges
