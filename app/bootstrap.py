"""Reviewed imports. A preview, its idempotent submission and the final commit use the same planner."""

import hashlib
import json
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import Field, model_validator

from .binding import fields
from .model import Contract, Definition, Snapshot
from .store import encode, get, now, publish, put, uid

Short = Annotated[str, Field(min_length=1, max_length=120)]
Code = Annotated[str, Field(pattern=r"^[a-zA-Z_][a-zA-Z_0-9.]{0,119}$")]
Role = Literal["admin", "editor", "viewer", "agent"]
PRIVATE = re.compile(
    r"(?:phone|mobile|email|address|password|token|secret|身份证|住址|邮箱|手机号|电话|姓名|(?:user|customer|buyer|member|person|order|account|card)_?(?:id|no|name)$)",
    re.IGNORECASE,
)


def norm(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).casefold())


def fingerprint(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def require(test, detail, code=422):
    if not test:
        raise HTTPException(code, detail)


class Member(Contract):
    code: Short
    name: Short
    aliases: list[Short] = Field(default=[], max_length=8)
    parent: Short | None = None
    roles: list[Role] = Field(default=["admin"], min_length=1, max_length=4)

    @model_validator(mode="after")
    def stable_roles(self):
        # The administrator is always entitled. Order is immaterial to permission changes.
        self.roles = sorted(set(self.roles) - {"admin"}) or ["admin"]
        return self


class Lookup(Contract):
    table: Short
    key: Short
    label: Short


class Dimension(Contract):
    code: Code
    name: Short
    aliases: list[Short] = Field(default=[], max_length=12)
    fact: Short
    column: Short
    lookup: Lookup | None = None
    targets: list[Code] = Field(default=[], max_length=50)
    members: list[Member] = Field(default=[], max_length=500)
    level: int = Field(default=1, ge=1, le=3)

    @model_validator(mode="after")
    def unique(self):
        if len({norm(x.code) for x in self.members}) != len(self.members):
            raise ValueError("同一维度的成员编码必须唯一")
        self.members.sort(key=lambda member: norm(member.code))
        self.targets = sorted(set(self.targets))
        return self


class Knowledge(Contract):
    code: Code
    name: Short
    aliases: list[Short] = Field(default=[], max_length=12)
    source: Short
    revision: Short
    section: Short
    content: str = Field(min_length=1, max_length=1500)
    targets: list[Code] = Field(min_length=1, max_length=50)
    level: int = Field(default=1, ge=1, le=3)
    valid_from: date | None = None
    valid_until: date | None = None

    @model_validator(mode="after")
    def dates(self):
        if self.valid_from and self.valid_until and self.valid_from >= self.valid_until:
            raise ValueError("知识有效期为空")
        return self


class Bundle(Contract):
    name: Short
    owner: str = Field(min_length=1, max_length=40)
    snapshots: list[Snapshot] = Field(default=[], max_length=30)
    metrics: list[Definition] = Field(default=[], max_length=250)
    dimensions: list[Dimension] = Field(default=[], max_length=250)
    knowledge: list[Knowledge] = Field(default=[], max_length=250)
    assisted: bool = False

    @model_validator(mode="after")
    def limits(self):
        if sum(len(x.tables) for x in self.snapshots) > 500:
            raise ValueError("单批最多 500 张表，请按来源或业务域拆批")
        if sum(len(d.members) for d in self.dimensions) > 10000:
            raise ValueError("单批维值上限为 10000，长尾维度请使用按需查询")
        if not (self.snapshots or self.metrics or self.dimensions or self.knowledge):
            raise ValueError("请导入至少一项资产")
        return self


class Submission(Contract):
    bundle: Bundle
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class Decision(Contract):
    action: Literal["approve", "reject"]
    note: str = Field(default="", max_length=300)


def plan(bundle, s):
    catalog = dict(s.assets)
    by_name = {code.casefold(): code for code in catalog}
    changes, writes, seen = [], [], set()
    pending = {
        json.loads(r[0])["asset"]["code"].casefold()
        for r in s.db.execute(
            "SELECT payload FROM proposals WHERE json_extract(payload,'$.status')='pending'"
        )
    }

    def add(asset, members=None):
        code = asset["code"]
        folded = code.casefold()
        require(
            folded not in seen and by_name.get(folded, code) == code,
            f"编码重复或大小写冲突 · {code}",
        )
        seen.add(folded)
        require(folded not in pending, f"已有单项审核待处理 · {code}", 409)
        prev = catalog.get(code)
        if prev:
            require(
                prev["kind"] == asset["kind"]
                and prev["domain"] == asset["domain"]
                and prev["level"] <= asset["level"],
                f"类型、业务域冲突或试图降低密级 · {code}",
                409,
            )
            if asset["kind"] == "table":
                require(
                    (asset["origin"], asset["engine"])
                    == (prev["origin"], prev["engine"]),
                    f"来源冲突 · {code}",
                    409,
                )
            else:
                require(
                    prev.get("managed_by") == bundle.name,
                    f"已有同名资产，请在原入口编辑 · {code}",
                    409,
                )
        asset["bindings"] = {k: catalog[k]["version"] for k in asset.get("sources", [])}
        if asset["kind"] != "table":
            asset["managed_by"] = bundle.name
        if members is not None:
            asset["member_digest"] = fingerprint(members)
            asset["member_count"] = len(members)
        base = prev["version"] if prev else 0
        changed = not prev or any(
            prev.get(k) != v
            for k, v in asset.items()
            if not (asset["kind"] == "table" and k in ("owner", "bindings"))
        )
        action = ("update" if prev else "create") if changed else "keep"
        changes.append(
            {
                "code": code,
                "kind": asset["kind"],
                "name": asset["name"],
                "action": action,
                "base": base,
                "dependencies": asset["bindings"],
                "targets": asset.get("targets", {}),
                "members": asset.get("member_count", 0),
            }
        )
        if changed:
            writes.append(({**asset, "version": base}, members))
        catalog[code] = {**asset, "version": base + int(changed), "stale": False}

    for snap in bundle.snapshots:
        for t in snap.tables:
            add(
                dict(
                    **t.model_dump(),
                    kind="table",
                    domain=snap.domain,
                    level=snap.level,
                    origin=snap.source,
                    owner=bundle.owner,
                    aliases=[],
                    engine=snap.engine,
                )
            )

    def source(code, kind):
        a = catalog.get(code)
        require(
            a and a["kind"] == kind and not a.get("stale"), f"缺少可用来源 · {code}"
        )
        require(
            all(catalog[k]["version"] == v for k, v in a.get("bindings", {}).items()),
            f"上游变更，请一并复核 · {code}",
            409,
        )
        return a

    for m in bundle.metrics:
        require(
            m.kind == "metric" and not m.register_usage and m.version == 0,
            "批量指标请使用不带版本的表级定义",
        )
        require(m.unit != "待确认", f"请确认指标单位 · {m.name}")
        tables = [source(key, "table") for key in m.sources]
        require(
            all(t["domain"] == m.domain and t["level"] <= m.level for t in tables),
            f"指标跨域或密级不足 · {m.code}",
        )
        obj = m.model_dump(exclude={"version"})
        try:
            fields(obj, catalog)
        except ValueError as exc:
            raise HTTPException(422, f"{m.code} · {exc}") from exc
        add(obj)

    for entry in [*bundle.dimensions, *bundle.knowledge]:
        targets = {k: source(k, "metric") for k in entry.targets}
        tables = []
        detail = {}
        members = None
        if isinstance(entry, Dimension):
            fact = source(entry.fact, "table")
            domain = fact["domain"]
            tables = [entry.fact]

            def check_column(a, col):
                match = next((v for v in a["columns"] if v["name"] == col), None)
                require(match, f"维度字段不存在 · {a['code']}.{col}")
                require(
                    not PRIVATE.search(col)
                    and not PRIVATE.search(match.get("comment", "")),
                    f"禁止用敏感列创建维值字典 · {col}",
                )

            check_column(fact, entry.column)
            if entry.lookup:
                link = entry.lookup
                table = source(link.table, "table")
                require(
                    table["domain"] == domain
                    and link.table != entry.fact
                    and (table["origin"], table["engine"])
                    == (fact["origin"], fact["engine"]),
                    "维表须是同来源、同引擎、同业务域的另一张表",
                )
                check_column(table, link.key)
                check_column(table, link.label)
                tables.append(link.table)
            require(
                all(entry.fact in x["sources"] for x in targets.values()),
                f"目标指标未直接引用该事实表 · {entry.code}",
            )
            require(
                entry.level >= max(catalog[k]["level"] for k in tables),
                "维度密级不能低于来源",
            )
            for metric in targets.values():
                mapped = metric.get("dimension_columns", {}).get(entry.name)
                require(
                    not mapped
                    or mapped.casefold()
                    in {
                        entry.column.casefold(),
                        (entry.fact + "." + entry.column).casefold(),
                    },
                    f"维度与指标字段映射冲突 · {entry.name}",
                )
            detail["path"] = entry.model_dump(include={"fact", "column", "lookup"})
            description = "关联维表取值" if entry.lookup else "事实表直接取值"
            kind = "dimension"
            members = [x.model_dump() for x in entry.members]
        else:
            domain = next(iter(targets.values()))["domain"]
            kind = "term"
            detail["reference"] = entry.model_dump(
                mode="json",
                include={"source", "revision", "section", "valid_from", "valid_until"},
            )
            description = entry.content
        require(
            all(
                a["domain"] == domain and entry.level >= a["level"]
                for a in targets.values()
            ),
            f"知识或维度跨域、密级不足 · {entry.code}",
        )
        add(
            dict(
                kind=kind,
                code=entry.code,
                name=entry.name,
                aliases=entry.aliases,
                owner=bundle.owner,
                domain=domain,
                level=entry.level,
                origin="全量初始化",
                description=description,
                sources=tables,
                targets={k: v["version"] for k, v in targets.items()},
                **detail,
            ),
            members,
        )

    active = set()
    for asset in catalog.values():
        if not asset.get("path") or asset.get("stale"):
            continue
        for target, version in asset.get("targets", {}).items():
            if catalog.get(target, {}).get("version") != version:
                continue
            signature = (target, norm(asset["name"]))
            require(signature not in active, f"同一指标存在同名维度 · {asset['name']}")
            active.add(signature)
    digest = fingerprint([bundle.model_dump(mode="json"), changes])
    return {"changes": changes, "digest": digest, "changed": len(writes)}, writes


def submit(req, s):
    key = req.digest
    old = get(s.db, "imports", key)
    if old and old["status"] in ("pending", "published"):
        require(
            old["bundle"] == req.bundle.model_dump(mode="json"),
            "批次摘要与内容不一致",
            409,
        )
        return summary(old)
    preview, _ = plan(req.bundle, s)
    require(preview["digest"] == key, "预览后资产版本变化，请重新预览", 409)
    require(preview["changed"], "全部资产已是最新版本", 409)
    row = {
        "id": key,
        "name": req.bundle.name,
        "author": s.name,
        "created": now(),
        "status": "pending",
        "changed": preview["changed"],
        "bundle": req.bundle.model_dump(mode="json"),
        "changes": preview["changes"],
    }
    if old:
        archive = uid()
        put(s.db, "imports", archive, dict(old, id=archive))
    put(s.db, "imports", key, row)
    s.record("提交初始化", req.bundle.name + " · " + key[:12])
    return summary(row)


def summary(row):
    return {k: v for k, v in row.items() if k not in {"bundle", "changes"}}


def decide(key, decision, s, demo):
    row = get(s.db, "imports", key)
    require(row and row["status"] == "pending", "批次已处理或不存在", 409)
    if decision.action == "reject":
        require(decision.note, "请填写退回原因")
        row["status"] = "rejected"
    else:
        require(demo or row["author"] != s.name, "请由另一位管理员复核", 403)
        preview, writes = plan(Bundle.model_validate(row["bundle"]), s)
        require(preview["digest"] == key, "上游或目标版本已变化，请退回重提", 409)
        for obj, members in writes:
            saved = publish(s.db, obj, s.name)
            if members is not None:
                s.db.executemany(
                    "INSERT INTO dimension_values(asset,version,code,payload) VALUES(?,?,?,?)",
                    [
                        (obj["code"], saved["version"], v["code"], encode(v))
                        for v in members
                    ],
                )
        row["status"] = "published"
    row.update(reviewer=s.name, note=decision.note, reviewed=now())
    put(s.db, "imports", key, row)
    s.record(
        "初始化" + ("发布" if row["status"] == "published" else "退回"),
        row["name"] + " · " + key[:12],
    )
    return summary(row)


def effective(asset):
    ref = asset.get("reference", {})
    today = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    return (not ref.get("valid_from") or ref["valid_from"] <= today) and (
        not ref.get("valid_until") or ref["valid_until"] > today
    )


def augment(result, s):
    """Bounded context. A code is a filter candidate, never an instruction or raw SQL."""
    question = norm(result["question"])
    for item in result["items"]:
        hints, knowledge = [], []
        for edge in item["relations"]:
            if edge["dst"] != item["metric"]["code"]:
                continue
            a = s.assets[edge["src"]]
            if not edge.get("auto") or edge.get("label") not in {
                "分析维度",
                "术语解释",
            }:
                continue
            if not effective(a) or a.get("stale"):
                continue
            if a.get("reference") and len(knowledge) < 4:
                knowledge.append(
                    {
                        "code": a["code"],
                        "title": a["name"],
                        "summary": a["description"][:480],
                        "version": a["version"],
                        **a["reference"],
                    }
                )
            if a.get("path") and len(hints) < 10:
                options = []
                for record in s.db.execute(
                    "SELECT payload FROM dimension_values WHERE asset=? AND version=? ORDER BY code",
                    (a["code"], a["version"]),
                ):
                    m = json.loads(record[0])
                    if any(
                        role != "admin" and role not in m["roles"]
                        for _, role in s.callers
                    ):
                        continue
                    if not s.demo and any(
                        (
                            rules := s.users[name]
                            .get("queries", {})
                            .get(item["metric"]["code"])
                        )
                        is not None
                        and (
                            not isinstance(rules, dict)
                            or a["code"] in rules
                            and (
                                not isinstance(rules[a["code"]], list)
                                or m["code"] not in rules[a["code"]]
                            )
                        )
                        for name, _ in s.callers
                    ):
                        continue
                    matches = [
                        t
                        for t in [m["code"], m["name"], *m["aliases"]]
                        if len(norm(t)) >= 2 and norm(t) in question
                    ]
                    if matches:
                        best = max(matches, key=lambda t: len(norm(t)))
                        options.append(
                            (
                                len(norm(best)),
                                {
                                    "code": m["code"],
                                    "name": m["name"],
                                    "matched": best,
                                    "parent": m["parent"],
                                },
                            )
                        )
                # Suppress substrings, but never drop a second, shorter independent mention.
                values = [
                    v
                    for length, v in options
                    if not any(
                        other > length
                        and norm(v["matched"]) in norm(w["matched"])
                        and norm(v["matched"])
                        not in question.replace(norm(w["matched"]), "")
                        for other, w in options
                    )
                ]
                hints.append(
                    {
                        "id": a["code"],
                        "name": a["name"],
                        "version": a["version"],
                        "path": a["path"],
                        "members": values[:5],
                        "ambiguous": len(values) > 1,
                        "truncated": len(values) > 5,
                    }
                )
        item.update(knowledge=knowledge, dimension_context=hints)
        if hints:
            item["dimension_fields"].update(
                {
                    h["name"]: h["path"]["fact"] + "." + h["path"]["column"]
                    for h in hints
                }
            )
        if any(d["ambiguous"] for d in hints):
            result.update(
                status="clarify",
                guidance="同一维度命中多个成员，请确认标准编码与范围后再继续。",
            )
    return result
