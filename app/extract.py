"""Static analysis only. Never import user Python or run SQL."""

import hashlib
import re
from collections import Counter

import sqlglot
from sqlglot import exp

from .importers import DYNAMIC, sources
from .model import Extract

LOOKUP = {
    "gmv": ("支付金额", "元", ["成交额", "交易金额"]),
    "pay_amount": ("支付金额", "元", ["支付总额", "GMV"]),
    "order_amount": ("订单金额", "元", ["订单总额"]),
    "refund_amount": ("退款金额", "元", ["退款额"]),
    "orders": ("订单数", "笔", ["订单量"]),
    "pay_orders": ("支付订单数", "笔", ["成交订单数"]),
    "dau": ("日活跃用户数", "人", ["日活"]),
    "uv": ("独立访客数", "人", ["访客数"]),
    "pv": ("页面浏览量", "次", ["浏览量"]),
    "pay_users": ("支付用户数", "人", ["购买人数"]),
}


def candidates(tree, entry, assets, info):
    fields = entry.fields
    found = []
    ctes = {t.alias for t in tree.find_all(exp.CTE)}
    tables = list(
        dict.fromkeys(
            ".".join(i.name for i in t.parts)
            for t in tree.find_all(exp.Table)
            if t.name not in ctes
        )
    )
    source = []
    missing = []
    for t in tables:
        exact = [
            k
            for k, a in assets.items()
            if a["kind"] == "table" and k.lower() == t.lower()
        ]
        matches = exact or [
            k
            for k, a in assets.items()
            if a["kind"] == "table" and k.lower().endswith("." + t.lower())
        ]
        if len(matches) == 1:
            source += matches
        else:
            missing.append(t)
    # Keep source qualifiers stable even when the report uses SQL aliases.
    aliases_to_tables = {t.alias: t.name for t in tree.find_all(exp.Table) if t.alias}

    def clean(expr, aliases_to_tables=aliases_to_tables):
        cp = expr.copy()
        for col in cp.find_all(exp.Column):
            if col.table in aliases_to_tables:
                col.set("table", exp.to_identifier(aliases_to_tables[col.table]))
        return cp.sql(comments=False, dialect="mysql")

    filters = tree.args.get("where")
    conditions = clean(filters.this) if filters else ""
    group = tree.args.get("group")
    dims = entry.dimensions or ([clean(e) for e in group.expressions] if group else [])
    warnings = []
    if entry.engine == "SQL日志":
        warnings.append("日志反映历史查询习惯，请复核统计范围与粒度")
        if info["masked"]:
            warnings.append("常量已替换为 ?，请逐项核对，勿把临时筛选当作固定口径")
    if missing:
        warnings += ["请绑定来源表：" + "、".join(missing)]
    if (
        ctes
        or tree.args.get("joins")
        or tree.find(exp.Subquery)
        or tree.args.get("having")
    ):
        warnings += ["复杂查询，请复核关联条件、去重规则和子查询过滤范围"]
    for i, select in enumerate(tree.expressions):
        expr = select.this if isinstance(select, exp.Alias) else select
        agg = expr.find(exp.AggFunc)
        if agg is None:
            continue
        alias = select.alias or f"metric_{i + 1}"
        key = alias.lower()
        field = fields.get(alias, {}) if isinstance(fields, dict) else {}
        if not isinstance(field, dict):
            field = {}
        cols = [c.name for c in expr.find_all(exp.Column)]
        comments = [
            c["comment"]
            for k in source
            for c in assets[k]["columns"]
            if c["name"] in cols and c["comment"]
        ]
        func = {
            "sum": "合计",
            "avg": "平均值",
            "count": "计数",
            "max": "最大值",
            "min": "最小值",
        }.get(agg.key, "统计值")
        display = (
            alias if re.search("[一-龥]", alias) or not comments else comments[0] + func
        )
        name, unit, aliases = LOOKUP.get(
            key, (display, "次" if agg.key == "count" else "", [])
        )
        original = field.get("name") or field.get("label") or name
        name = original if isinstance(original, str) else name
        other = field.get("aliases", [])
        if isinstance(other, str):
            other = re.split("[,，、]", other)
        aliases = list(
            dict.fromkeys(
                aliases
                + (
                    [x for x in other if isinstance(x, str)]
                    if isinstance(other, list)
                    else []
                )
                + ([alias] if alias else [])
            )
        )
        formula = clean(expr)
        desc = (
            field.get("description")
            or f"按{'、'.join(dims) or '查询范围'}统计{'、'.join(comments) or '、'.join(cols) or '记录'}的{func}"
            + (
                f"，筛选条件为 {conditions}"
                if conditions and entry.engine != "SQL日志"
                else ""
            )
            + "。"
        )
        code = (
            alias
            if re.fullmatch("[a-zA-Z_][a-zA-Z_0-9.]*", alias)
            else f"metric_{len(found) + 1}"
        )
        found.append(
            {
                "name": name,
                "code": code,
                "kind": "metric",
                "origin": f"{entry.engine} · {entry.title}",
                "provenance": dict(info),
                "time_field": entry.time_field,
                "description": str(desc),
                "formula": formula,
                "unit": str(field.get("unit") or unit),
                "grain": entry.grain or "、".join(dims) or "查询范围",
                "filters": conditions,
                "dimensions": dims,
                "dimension_columns": entry.dimension_columns,
                "aliases": [x for x in aliases if x and x != name],
                "sources": source,
                "domain": assets[source[0]]["domain"] if source else "",
                "level": max([assets[s]["level"] for s in source] or [1]),
                "evidence": tree.sql(comments=False)[:4000],
                "register_usage": entry.engine != "SQL日志",
                "warnings": warnings
                + (
                    ["已有相同编码，请核对后修改编码或编辑已有指标"]
                    if any(k.casefold() == code.casefold() for k in assets)
                    else []
                ),
            }
        )

    return found


def mask(tree):
    """Replace constants before building any history response or fingerprint."""

    def clean(node):
        if (
            isinstance(node, exp.Literal)
            and isinstance(node.parent, exp.Count)
            and node.is_int
            and node.this == "1"
        ):
            return exp.Star()
        if isinstance(
            node,
            (
                exp.Literal,
                exp.HexString,
                exp.ByteString,
                exp.BitString,
                exp.RawString,
                exp.National,
            ),
        ):
            return exp.Placeholder()
        return node

    return tree.transform(clean)


def parse(req: Extract, assets):
    text = req.content.lstrip("\ufeff").strip()
    if req.format in {"FineReport", "帆软"} and text.startswith("<"):
        from .frm import inspect_xml

        form = inspect_xml(text, req, assets)
        if form is not None:
            return form
    log = req.format == "SQL日志"
    found = []
    groups = {}
    reasons = Counter()
    total = 0
    accepted = 0
    for entry in sources(req):
        sql = entry.sql
        trees = []
        issue = entry.warning
        if not sql:
            issue = issue or "失败记录、缺少 SQL 或格式异常"
        elif len(sql) > 50000 or DYNAMIC.search(sql):
            issue = "查询过长或包含动态模板"
        else:
            try:
                trees = sqlglot.parse(sql, read=req.dialect)
            except (sqlglot.errors.SqlglotError, RecursionError):
                issue = "SQL 语法或方言不匹配"
        if issue:
            total += 1
            if total > 5000:
                raise ValueError("单次最多分析 5000 条记录，请拆分文件")
            reasons[issue] += 1
            continue
        for tree in trees:
            total += 1
            if total > 5000:
                raise ValueError("单次最多分析 5000 条记录，请拆分文件")
            if not isinstance(tree, exp.Select):
                reasons["非 SELECT 查询"] += 1
                continue
            fingerprint = ""
            if log:
                tree = mask(tree)
                normalized = tree.sql(comments=False, normalize=True)
                fingerprint = hashlib.sha256(
                    (req.dialect + "|" + normalized).encode()
                ).hexdigest()[:16]
                if fingerprint in groups:
                    for m in groups[fingerprint]:
                        m["provenance"]["frequency"] += 1
                    accepted += 1
                    continue
            info = {
                "container": req.name,
                "dataset": entry.dataset,
                "dialect": req.dialect,
                "frequency": 1,
                "template_id": fingerprint,
                "masked": log and tree.find(exp.Placeholder) is not None,
            }
            items = candidates(tree, entry, assets, info)
            if not items:
                reasons["外层查询没有可识别的聚合度量"] += 1
                continue
            if log:
                groups[fingerprint] = items
            accepted += 1
            found.extend(items)
            if len(found) > 5000:
                raise ValueError("候选过多，请按主题或时间范围拆分文件")
    if not found:
        raise ValueError(
            "未识别可提取的聚合指标。"
            + ("、".join(reasons) or "请检查是否含静态聚合查询或度量定义")
        )
    if log:
        found.sort(key=lambda c: -c["provenance"]["frequency"])
    codes = Counter(m["code"].casefold() for m in found)
    for m in found:
        if codes[m["code"].casefold()] > 1:
            m["warnings"].append("本批次有相同指标编码，请核对公式和来源并调整编码")
    return {
        "candidates": found[:100],
        "skipped": sum(reasons.values()),
        "reasons": dict(reasons),
        "stats": {
            "total": total,
            "accepted": accepted,
            "unique": len(groups) if log else accepted,
            "duplicates": accepted - len(groups) if log else 0,
            "metrics": len(found),
            "truncated": max(0, len(found) - 100),
        },
    }
