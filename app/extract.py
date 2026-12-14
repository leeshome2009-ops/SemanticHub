"""Static analysis only. Never import user Python or run SQL."""

import ast
import json
import re

import sqlglot
from defusedxml.ElementTree import fromstring
from sqlglot import exp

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


def queries(req):
    text = req.content.strip()
    if req.format == "Python":
        tree = ast.parse(text)
        dynamic = {
            id(n)
            for expr in ast.walk(tree)
            if isinstance(expr, (ast.JoinedStr, ast.BinOp))
            or (
                isinstance(expr, ast.Call)
                and isinstance(expr.func, ast.Attribute)
                and expr.func.attr in ("format", "format_map")
            )
            for n in ast.walk(expr)
        }
        for obj in ast.walk(tree):
            if (
                isinstance(obj, ast.Constant)
                and isinstance(obj.value, str)
                and re.match(r"^\s*(with|select)\b", obj.value, re.IGNORECASE)
            ) and id(obj) not in dynamic:
                yield obj.value, {}
    elif req.format == "SQL" or re.match(r"^(with|select)\b", text, re.IGNORECASE):
        yield text, {}
    elif text.startswith("<"):
        for node in fromstring(text).iter():
            if (
                node.tag.rsplit("}", 1)[-1].lower()
                in ("sql", "query", "querytext", "statement")
                and node.text
            ):
                yield node.text, {}
    else:

        def walk(v):
            if isinstance(v, dict):
                for k, child in v.items():
                    if k.lower() in (
                        "sql",
                        "query",
                        "sqltext",
                        "statement",
                    ) and isinstance(child, str):
                        yield child, v.get("fields", {})
                    elif isinstance(child, (dict, list)):
                        yield from walk(child)
            elif isinstance(v, list):
                for child in v:
                    yield from walk(child)

        yield from walk(json.loads(text))


def parse(req: Extract, assets):
    found = []
    skipped = 0
    for sql, fields in queries(req):
        if len(sql) > 50000 or re.search(r"\$\{|\{\{|<%|%\(", sql):
            skipped += 1
            continue
        try:
            trees = sqlglot.parse(sql, read="mysql")
        except sqlglot.errors.SqlglotError:
            skipped += 1
            continue
        for tree in trees:
            if not isinstance(tree, exp.Select):
                skipped += 1
                continue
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
            aliases_to_tables = {
                t.alias: t.name for t in tree.find_all(exp.Table) if t.alias
            }

            def clean(expr, aliases_to_tables=aliases_to_tables):
                cp = expr.copy()
                for col in cp.find_all(exp.Column):
                    if col.table in aliases_to_tables:
                        col.set(
                            "table", exp.to_identifier(aliases_to_tables[col.table])
                        )
                return cp.sql(comments=False)

            filters = tree.args.get("where")
            conditions = clean(filters.this) if filters else ""
            group = tree.args.get("group")
            dims = [e.sql() for e in group.expressions] if group else []
            warnings = []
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
                    alias
                    if re.search("[一-龥]", alias) or not comments
                    else comments[0] + func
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
                        + [alias]
                    )
                )
                formula = clean(expr)
                desc = (
                    field.get("description")
                    or f"按{'、'.join(dims) or '查询范围'}统计{'、'.join(comments) or '、'.join(cols) or '记录'}的{func}"
                    + (f"，筛选条件为 {conditions}" if conditions else "")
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
                        "origin": f"{req.format} · {req.name}",
                        "description": str(desc),
                        "formula": formula,
                        "unit": str(field.get("unit") or unit),
                        "grain": "、".join(dims) or "查询范围",
                        "filters": conditions,
                        "dimensions": dims,
                        "aliases": [x for x in aliases if x != name],
                        "sources": source,
                        "domain": assets[source[0]]["domain"] if source else "",
                        "level": max([assets[s]["level"] for s in source] or [1]),
                        "evidence": tree.sql(comments=False)[:4000],
                        "register_usage": True,
                        "warnings": warnings
                        + (
                            ["已有相同编码，请核对后修改编码或编辑已有指标"]
                            if code in assets
                            else []
                        ),
                    }
                )
                if len(found) > 100:
                    raise ValueError("单次最多提取 100 项")
    if not found:
        raise ValueError(
            "未识别可提取的聚合指标。请提供静态 SELECT 聚合查询，动态模板请先展开。"
        )
    return {"candidates": found, "skipped": skipped}
