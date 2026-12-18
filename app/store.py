import json
import os
import secrets
import sqlite3
from collections import OrderedDict, defaultdict, deque
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock

DB = Path(os.environ.get("HUB_DATABASE", "runtime/catalog.sqlite3"))
DEMO = os.environ.get("HUB_DEMO") == "1"


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def encode(o):
    return json.dumps(o, ensure_ascii=False, allow_nan=False)


def uid():
    return secrets.token_hex(10)


@contextmanager
def connection(*, readonly=False):
    target = DB.resolve().as_uri() + "?mode=ro" if readonly else DB
    db = sqlite3.connect(target, uri=readonly, timeout=10, check_same_thread=False)
    db.row_factory = sqlite3.Row
    try:
        with db:
            if readonly:
                db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


@contextmanager
def serve_catalog():
    # Keep one idle autocommit handle open for the process lifetime. Otherwise
    # closing the last writer checkpoints and tears down the WAL on each request.
    anchor = sqlite3.connect(DB, isolation_level=None)
    try:
        anchor.execute("PRAGMA schema_version").fetchone()
        with connection(readonly=True) as db:
            view = snapshot(db, get(db, "roles", "admin"))
            _ = view.terms
        del view, _
        yield
    finally:
        anchor.close()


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
    # journal_mode is persistent and must be changed outside a transaction.
    db = sqlite3.connect(DB, timeout=10)
    try:
        if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
            raise RuntimeError("目录需要支持 SQLite WAL 的本地文件系统")
    finally:
        db.close()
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
        # A committed data revision works across application workers and direct
        # SQLite imports. Rollbacks, audit rows and session activity do not evict it.
        db.execute("""CREATE TABLE IF NOT EXISTS catalog_revision(
          singleton INTEGER PRIMARY KEY CHECK(singleton=1), epoch TEXT NOT NULL, rev INTEGER NOT NULL)""")
        db.execute("INSERT OR IGNORE INTO catalog_revision VALUES(1,?,0)", (uid(),))
        for table in ("assets", "edges"):
            for action in ("insert", "update", "delete"):
                db.execute(f"""CREATE TRIGGER IF NOT EXISTS version_{table}_{action}
                             AFTER {action} ON {table} BEGIN
                             UPDATE catalog_revision SET rev=rev+1 WHERE singleton=1;
                             END""")
        db.execute(
            "CREATE INDEX IF NOT EXISTS assets_id_nocase ON assets(id COLLATE NOCASE)"
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS history_by_asset ON history(json_extract(payload,'$.code'))"
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS proposals_status ON proposals(json_extract(payload,'$.status'))"
        )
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


def _project(raw, links, role):
    """Propagate invisibility and drift once per dependency, including deep chains."""
    domains = set(role["domains"])
    assets = {
        a["code"]: a
        for a in raw
        if a["level"] <= role["level"] and ("*" in domains or a["domain"] in domains)
    }
    users = defaultdict(list)
    missing = deque()
    for code, a in assets.items():
        for key in a.get("sources", []):
            users[key].append(code)
            if key not in assets:
                missing.append(code)
    while missing:
        code = missing.popleft()
        if assets.pop(code, None) is not None:
            missing.extend(users.get(code, ()))
    stale = set()
    for k, a in assets.items():
        if any(
            key not in assets or assets[key]["version"] != v
            for key, v in a.get("bindings", {}).items()
        ):
            stale.add(k)
    todo = deque(stale)
    while todo:
        for code in users.get(todo.popleft(), ()):
            if code not in stale and code in assets:
                stale.add(code)
                todo.append(code)
    assets = {k: {**a, "stale": k in stale} for k, a in assets.items()}
    edges = [e for e in links if e["src"] in assets and e["dst"] in assets]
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


# Only published, read-only views enter this cache. Raw columns and edges are
# shared between permission projections, never exposed without filtering.
_lock = RLock()
_revision = None
_raw = None
_views = OrderedDict()


def snapshot(db, role):
    from .browse import View

    global _revision, _raw
    epoch, rev = db.execute(
        "SELECT epoch,rev FROM catalog_revision WHERE singleton=1"
    ).fetchone()
    key = (role["id"], role["level"], tuple(sorted(role["domains"])))
    if db.total_changes:
        # A rollback may reuse its revision number. Never publish uncommitted data.
        return View(*_project(read(db, "assets"), read(db, "edges"), role))
    with _lock:
        if _revision != (epoch, rev):
            _raw = read(db, "assets"), read(db, "edges")
            _revision = epoch, rev
            _views.clear()
        if key not in _views:
            if len(_views) >= 6:
                _views.popitem(last=False)
            _views[key] = View(*_project(*_raw, role))
        _views.move_to_end(key)
        return _views[key]


def visibility(db, role):
    view = snapshot(db, role)
    return view.assets, view.edges
