"""Role-scoped read projections. Never share identities, approvals or audit rows."""

import json
from collections import defaultdict
from functools import cached_property, lru_cache
from itertools import islice
from typing import Literal

from fastapi import HTTPException, Query, Response
from fastapi.responses import JSONResponse

from .store import read

SUMMARY = (
    "code",
    "kind",
    "name",
    "owner",
    "domain",
    "version",
    "metric_type",
    "stale",
    "updated",
)
Page = Literal[
    "full", "shell", "sources", "review", "agent", "analysis", "audit", "init"
]


def summary(a):
    return {k: a[k] for k in SUMMARY if k in a}


def detail(a, editor):
    return a if editor else {k: v for k, v in a.items() if k != "evidence"}


class View:
    """Immutable for the life of a catalog revision and effective grant."""

    def __init__(self, assets, edges):
        self.assets = assets
        self.edges = edges
        self.adj = defaultdict(list)
        self.targets = defaultdict(list)
        for e in edges:
            self.adj[e["src"]].append(e)
            self.adj[e["dst"]].append(e)
        self.codes = list(assets)
        self.domains = sorted({a["domain"] for a in assets.values()})
        self.lower_codes = defaultdict(list)
        self.groups = defaultdict(list)
        self.search = {}
        for k, a in assets.items():
            self.lower_codes[k.lower()].append(k)
            self.groups[a["kind"]].append(k)
            self.search[k] = " ".join([a["name"], k, *a.get("aliases", [])]).lower()
            for target in a.get("targets", {}):
                self.targets[target].append(a)
        self.default_root = max(
            assets,
            key=lambda k: (
                not assets[k]["stale"],
                assets[k]["kind"] == "metric",
                assets[k].get("updated") or "",
                len(self.adj.get(k, ())),
                k,
            ),
            default="",
        )

    @cached_property
    def terms(self):
        from .analysis import TermIndex

        return TermIndex(self.assets, self.edges)

    def matching(self, q, kinds, domain, active, exclude):
        q = q.strip().lower()
        pool = self.groups.get(next(iter(kinds)), []) if len(kinds) == 1 else self.codes
        if not q and not domain and not active and not exclude and len(kinds) <= 1:
            return pool
        return [
            k
            for k in pool
            if (not q or q in self.search[k])
            and (not domain or self.assets[k]["domain"] == domain)
            and (len(kinds) < 2 or self.assets[k]["kind"] in kinds)
            and (not active or not self.assets[k]["stale"])
            and k not in exclude
        ]

    def neighbourhood(self, root, depth, hidden, q):
        term = q.strip().lower()

        def match(edge):
            return (
                not term
                or term in edge["label"].lower()
                or any(
                    k != root and term in self.search[k]
                    for k in (edge["src"], edge["dst"])
                )
            )

        def visible(k):
            return k == root or self.assets[k]["kind"] not in hidden

        direct = {}
        for edge in self.adj.get(root, ()):
            other = edge["src"] if edge["dst"] == root else edge["dst"]
            if visible(other):
                direct.setdefault(other, edge)
                if match(edge):
                    yield edge, None
        if depth == 2:
            for node, connector in direct.items():
                for edge in self.adj.get(node, ()):
                    other = edge["dst"] if edge["src"] == node else edge["src"]
                    if other == root or not visible(other):
                        continue
                    if other in direct and node > other:
                        continue
                    if match(edge):
                        yield edge, connector


@lru_cache(maxsize=2)
def _full_fragment(view, editor):
    # The compatibility endpoint includes live session data and events separately.
    return JSONResponse(
        {
            "assets": [detail(a, editor) for a in view.assets.values()],
            "edges": view.edges,
        }
    ).body[:-1]


def _pending(s, all_records):
    if not s.editor:
        return [], 0
    if all_records:
        items = [p for p in read(s.db, "proposals") if s.visible_proposal(p)]
        return items, sum(p["status"] == "pending" for p in items)
    items = []
    count = 0
    for row in s.db.execute(
        "SELECT payload FROM proposals WHERE json_extract(payload,'$.status')='pending' ORDER BY rowid DESC"
    ):
        p = json.loads(row[0])
        if s.visible_proposal(p):
            count += 1
            if len(items) < 6:
                items.append(p)
    return items, count


def _check(s):
    if s.id == "agent":
        raise HTTPException(403, "服务身份请使用 Agent API")


def install(app, scope, downloadable):
    @app.get("/api/state")
    def state(view: Page = "full", focus: str = "", s=scope):
        _check(s)
        if (
            view in {"init", "audit"}
            and not s.admin
            or view == "review"
            and not s.editor
        ):
            raise HTTPException(403, "没有该操作权限")
        full = view == "full"
        proposals, pending = _pending(s, full or view == "review")
        meta = {
            "user": s.name,
            "role": s.role,
            "demo": s.demo,
            "downloadable": bool(s.admin and downloadable()),
            "roles": read(s.db, "roles") if s.admin else [],
            "proposals": proposals,
            "events": [
                dict(row)
                for row in s.db.execute(
                    "SELECT * FROM events ORDER BY rowid DESC LIMIT 200"
                )
            ]
            if s.admin and view in {"audit", "full"}
            else [],
        }
        if full:
            return Response(
                _full_fragment(s.view, s.editor) + b"," + JSONResponse(meta).body[1:],
                media_type="application/json",
            )
        assets = []
        edges = []
        if view == "init":
            assets = [s.assets[k] for k in s.view.groups.get("table", ())]
        elif view == "sources":
            for k in s.view.groups.get("table", ()):
                a = s.assets[k]
                assets.append(
                    {
                        **summary(a),
                        "aliases": a.get("aliases", []),
                        "engine": a.get("engine"),
                        "origin": a["origin"],
                        "column_count": len(a.get("columns", ())),
                    }
                )
        elif view == "agent":
            keys = dict.fromkeys(
                [
                    focus,
                    "retail.paid",
                    s.view.default_root,
                    *islice(
                        (
                            k
                            for k in s.view.groups.get("metric", ())
                            if not s.assets[k]["stale"]
                        ),
                        5,
                    ),
                ]
            )
            assets = [
                {**summary(s.assets[k]), "aliases": s.assets[k].get("aliases", [])}
                for k in keys
                if k in s.assets and s.assets[k]["kind"] == "metric"
            ]
        elif view == "analysis":
            assets = [
                {
                    **summary(a),
                    **{
                        f: a.get(f)
                        for f in ("aliases", "formula", "dimensions", "unit")
                    },
                }
                for a in s.assets.values()
                if a["kind"] == "metric"
            ]
            edges = [
                e
                for e in s.edges
                if e["label"] in ("计算因子", "影响因素")
                and s.assets[e["src"]]["kind"] == "metric"
            ]
        return JSONResponse(
            {
                **meta,
                "pending": pending,
                "total": len(s.assets),
                "domains": s.view.domains,
                "assets": assets,
                "edges": edges,
            }
        )

    @app.get("/api/catalog")
    def catalog(
        q: str = Query("", max_length=500),
        kind: str = "",
        domain: str = "",
        active: bool = False,
        exclude: str = Query("", max_length=12000),
        offset: int = Query(0, ge=0, le=100000000),
        size: int = Query(20, ge=1, le=100),
        s=scope,
    ):
        _check(s)
        matches = s.view.matching(
            q,
            set(kind.split(",")) - {""},
            domain,
            active,
            set(exclude.split(",")) - {""},
        )
        keys = matches[offset : offset + size]
        return JSONResponse(
            {
                "items": [summary(s.assets[k]) for k in keys],
                "total": len(matches),
                "domains": s.view.domains,
                "offset": offset,
                "size": size,
            }
        )

    @app.get("/api/assets/{code}")
    def asset(code: str, s=scope):
        _check(s)
        a = s.assets.get(code)
        if not a:
            raise HTTPException(404, "资产不存在或不可见")
        return JSONResponse(
            {
                "asset": detail(a, s.editor),
                "sources": [summary(s.assets[k]) for k in a.get("sources", ())],
            }
        )

    @app.get("/api/graph")
    def graph(
        root: str = "",
        depth: int = Query(1, ge=1, le=2),
        hidden: str = "",
        q: str = Query("", max_length=200),
        offset: int = Query(0, ge=0, le=100000000),
        size: int = Query(20, ge=1, le=50),
        export: bool = False,
        s=scope,
    ):
        _check(s)
        root = root or s.view.default_root
        if root and root not in s.assets:
            raise HTTPException(404, "中心资产不存在或不可见")
        pairs = s.view.neighbourhood(root, depth, set(hidden.split(",")) - {""}, q)
        if export:
            # Include paths for matching two-hop edges, just as on the canvas.
            expanded = {}
            for e, c in pairs:
                if c:
                    expanded[c["id"]] = c
                expanded[e["id"]] = e
            edges = list(expanded.values())
            keys = {k for e in edges for k in (e["src"], e["dst"])}
            if root:
                keys.add(root)
            return JSONResponse(
                {
                    "center": root,
                    "assets": [detail(s.assets[k], s.editor) for k in sorted(keys)],
                    "edges": edges,
                }
            )
        chunk = list(islice(pairs, offset, offset + size + 1))
        edges = [e for e, _ in chunk[:size]]
        ids = {e["id"] for e in edges}
        connectors = {c["id"]: c for _, c in chunk[:size] if c and c["id"] not in ids}
        nodes = dict.fromkeys([root] if root else [])
        for e in [*edges, *connectors.values()]:
            nodes[e["src"]] = nodes[e["dst"]] = None
        return JSONResponse(
            {
                "root": root,
                "assets": [summary(s.assets[k]) for k in nodes],
                "edges": edges,
                "connectors": list(connectors.values()),
                "more": len(chunk) > size,
                "offset": offset,
                "size": size,
            }
        )
