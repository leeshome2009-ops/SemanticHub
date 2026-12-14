"""Static inputs for metric discovery. No vendor connections or code execution."""

import ast
import csv
import io
import json
import re
from dataclasses import dataclass, field

import sqlglot
from defusedxml.ElementTree import fromstring
from sqlglot import exp

SQL_KEYS = {
    "sql",
    "query",
    "sqltext",
    "querysql",
    "stmt",
    "querytext",
    "statement",
    "statementtext",
    "sql语句",
    "执行sql",
    "查询语句",
}
TOPICS = {
    "businesssubjects",
    "businesssubject",
    "businesstopics",
    "businesstopic",
    "businesstheme",
    "businessthemes",
    "topics",
    "topic",
    "subjects",
    "subject",
    "业务主题",
}
DYNAMIC = re.compile(r"\$\{|\{\{|<%|%\(")


def norm(key):
    return re.sub(r"[\s_-]", "", str(key)).casefold()


@dataclass
class Source:
    sql: str
    engine: str
    title: str
    dataset: str = ""
    fields: dict = field(default_factory=dict)
    dimensions: list[str] = field(default_factory=list)
    dimension_columns: dict[str, str] = field(default_factory=dict)
    time_field: str = ""
    grain: str = ""
    warning: str = ""


def python_sql(text):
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
            and id(obj) not in dynamic
        ):
            yield obj.value


def fine_report(req, text):
    """read the dataset closest to Query, including namespaced CPT/FRM XML."""

    def walk(node, dataset="", fields=None):
        tag = norm(node.tag.rsplit("}", 1)[-1])
        if tag in {"tabledata", "dataset", "dbtabledata"}:
            dataset = node.get("name") or node.get("id") or dataset
            fields = {}
            for c in node.iter():
                if norm(c.tag.rsplit("}", 1)[-1]) not in ("field", "column"):
                    continue
                code = c.get("columnName") or c.get("name") or c.get("field")
                if code:
                    fields[code] = {
                        "name": c.get("caption")
                        or c.get("displayName")
                        or c.get("label"),
                        "aliases": c.get("aliases", ""),
                        "unit": c.get("unit"),
                        "description": c.get("description"),
                    }
        if tag in SQL_KEYS and node.text and node.text.strip():
            yield Source(
                node.text.strip(), req.format, req.name, dataset[:160], fields or {}
            )
        for child in node:
            yield from walk(child, dataset, fields)

    yield from walk(fromstring(text))


def entries(raw):
    if isinstance(raw, dict):
        return [
            dict(v, code=v.get("code", k))
            for k, v in raw.items()
            if isinstance(v, dict)
        ]
    return [v for v in raw if isinstance(v, dict)] if isinstance(raw, list) else []


def metadata(v):
    code = v.get("code") or v.get("fieldName") or v.get("id") or v.get("name")
    return str(code or ""), dict(
        v,
        name=v.get("displayName")
        or v.get("caption")
        or v.get("label")
        or v.get("name"),
        aliases=v.get("aliases", v.get("synonyms", [])),
    )


def metric_formula(m):
    expr = m.get("formula") or m.get("expression") or m.get("sqlExpression")
    if expr:
        # Basic FineBI aggregation functions and bracketed field references.
        expr = re.sub(r"\[([a-zA-Z_][\w.]*)\]", r"\1", str(expr))
        return re.sub(
            r"\b(SUM|AVG|MIN|MAX|COUNT)_AGG\s*\(", r"\1(", expr, flags=re.IGNORECASE
        )
    col = m.get("column") or m.get("sourceColumn") or m.get("fieldName")
    op = norm(m.get("aggregation") or m.get("aggregationType") or m.get("agg") or "")
    if col and op in {
        "sum",
        "avg",
        "min",
        "max",
        "count",
        "countdistinct",
        "distinctcount",
    }:
        return f"COUNT(DISTINCT {col})" if "distinct" in op else f"{op.upper()}({col})"
    return ""


def detail_source(queries, dialect):
    """Reuse the table and filters only for unambiguous single-source detail SQL."""
    if len(queries) != 1 or DYNAMIC.search(queries[0]) or len(queries[0]) > 50000:
        return None
    try:
        trees = sqlglot.parse(queries[0], read=dialect)
    except sqlglot.errors.SqlglotError:
        return None
    if len(trees) != 1 or not isinstance(trees[0], exp.Select):
        return None
    tree = trees[0]
    if any(
        tree.args.get(key)
        for key in (
            "distinct",
            "limit",
            "offset",
            "group",
            "having",
            "joins",
            "qualify",
            "with",
            "with_",
        )
    ):
        return None
    tables = list(tree.find_all(exp.Table))
    if len(tables) != 1 or any(
        not isinstance(p, (exp.Star, exp.Column)) for p in tree.expressions
    ):
        return None
    table = tables[0]
    condition = tree.args.get("where")
    if condition:
        for c in condition.find_all(exp.Column):
            if c.table == table.alias:
                c.set("table", None)
    return ".".join(p.name for p in table.parts), condition.this.sql(
        comments=False
    ) if condition else ""


def semantic_json(req, text):
    """Normalize documented, plaintext BI exchange records. Do not infer joins."""

    def walk(v, topic="", table=""):
        if isinstance(v, list):
            for entry in v:
                yield from walk(entry, topic, table)
            return
        if not isinstance(v, dict):
            return
        table = v.get("sourceTable") or v.get("tableName") or v.get("table") or table
        name = (
            v.get("topicName")
            or v.get("subjectName")
            or v.get("datasetName")
            or v.get("name")
            or ""
        )
        is_topic = (
            topic
            or req.format == "SmartBI业务主题"
            or v.get("topicName")
            or v.get("subjectName")
        )
        engine = (
            "SmartBI业务主题"
            if is_topic and req.format.startswith("SmartBI")
            else req.format
        )
        title = topic or name if engine in ("FineBI", "SmartBI业务主题") else req.name
        title = str(title or req.name)[:76]
        source_name = str(name or "")[:160]
        cols = entries(v.get("fields")) + entries(v.get("columns"))
        measures = entries(v.get("measures")) + entries(v.get("metrics"))
        dims = v.get("dimensions", [])
        dims = list(dims) if isinstance(dims, list) else entries(dims)
        for col in cols:
            role = norm(col.get("role") or col.get("fieldType") or col.get("type"))
            if role in {"measure", "metric", "度量", "指标"} or col.get("aggregation"):
                measures.append(col)
            elif role in {"dimension", "维度"}:
                dims.append(col)
        dim_names = []
        mappings = {}
        for d in dims:
            if isinstance(d, dict):
                column = d.get("column") or d.get("fieldName")
                d = d.get("displayName") or d.get("name") or column
                if isinstance(d, str) and isinstance(column, str) and column.strip():
                    mappings[d.strip()] = column.strip()
            if isinstance(d, str) and d.strip():
                dim_names.append(d.strip())
        attrs = {
            "engine": engine,
            "title": title,
            "dataset": source_name,
            "dimensions": list(dict.fromkeys(dim_names)),
            "dimension_columns": mappings,
            "time_field": str(v.get("timeField") or ""),
            "grain": str(v.get("grain") or ""),
        }
        queries = [
            q
            for key, q in v.items()
            if norm(key) in SQL_KEYS and isinstance(q, str) and q.strip()
        ]
        columns = dict(metadata(m) for m in cols + measures)
        base = detail_source(queries, req.dialect) if measures else None
        base_filter = ""
        if base:
            table, base_filter = base
            queries = []
        for sql in queries:
            yield Source(sql, fields=columns, **attrs)
        # A physical table + explicit measure is sufficient without a dataset SQL.
        # If both appear, the query is the evidence; avoid duplicating a second formula.
        if not queries:
            for index, m in enumerate(measures, 1):
                code, meta = metadata(m)
                code = code or f"metric_{index}"
                formula = metric_formula(m)
                physical = m.get("sourceTable") or m.get("table") or table
                if (
                    not formula
                    or not isinstance(physical, str)
                    or not re.fullmatch(r"[a-zA-Z_][\w.$]*", physical)
                ):
                    yield Source(
                        "", warning="度量缺少可读的来源表或聚合表达式", **attrs
                    )
                    continue
                filters = [
                    f
                    for f in (
                        base_filter,
                        v.get("filters"),
                        v.get("where"),
                        m.get("filters"),
                        m.get("where"),
                    )
                    if f
                ]
                if not all(isinstance(f, str) for f in filters):
                    yield Source("", warning="筛选规则需转换为静态 SQL 条件", **attrs)
                    continue
                safe = (
                    code
                    if re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", code)
                    else f"metric_{index}"
                )
                sql = f"SELECT {formula} AS {safe} FROM {physical}"
                if filters:
                    sql += " WHERE " + " AND ".join("(" + f + ")" for f in filters)
                yield Source(sql, fields={safe: meta}, **attrs)
        for key, child in v.items():
            n = norm(key)
            if n in {
                "fields",
                "columns",
                "measures",
                "metrics",
                "dimensions",
                "filters",
                "where",
            }:
                continue
            if n in TOPICS:
                for t in child if isinstance(child, list) else [child]:
                    if isinstance(t, dict):
                        tname = (
                            t.get("name")
                            or t.get("topicName")
                            or t.get("subjectName")
                            or req.name
                        )
                        yield from walk(t, tname, table)
            elif isinstance(child, (list, dict)):
                yield from walk(child, topic, table)

    yield from walk(json.loads(text))


def history(text):
    """Return one statement per log record. Ignore non-query metadata and failed runs."""

    pg_entry = re.compile(
        r"\b(?:statement|execute [^:]+):\s*((?:select|with)\b.*)", re.IGNORECASE
    )
    audit_entry = re.compile(
        r"(?:^|\|)\s*Stmt\s*=\s*(.+?)(?=\|[a-zA-Z]+?=|$)", re.IGNORECASE
    )

    def record(row):
        if isinstance(row, str):
            return row.strip()
        if not isinstance(row, dict):
            return ""
        keys = {norm(k): v for k, v in row.items()}
        state = norm(keys.get("status", keys.get("state", "")))
        if state in {
            "fail",
            "failed",
            "err",
            "error",
            "cancelled",
            "canceled",
            "失败",
            "取消",
            "exception",
            "timeout",
        }:
            return ""
        if norm(keys.get("type", "")) in {
            "querystart",
            "exceptionbeforestart",
            "exceptionwhileprocessing",
        }:
            return ""
        if isinstance(keys.get("message"), str):
            pg = pg_entry.search(keys["message"])
            if pg:
                return pg.group(1).strip()
        return next(
            (
                v.strip()
                for k, v in keys.items()
                if k in SQL_KEYS and isinstance(v, str) and v.strip()
            ),
            "",
        )

    first = text.splitlines()[0] if text else ""
    if (
        not first.startswith("{")
        and (audit_entry.search(first) or pg_entry.search(first))
        and not re.match(r"^(select|with)\b", first, re.IGNORECASE)
    ):
        for line in text.splitlines():
            if not line.strip():
                continue
            match = audit_entry.search(line) or pg_entry.search(line)
            if not match or re.search(
                r"\|State=(?:ERR|ERROR|FAIL)\b", line, re.IGNORECASE
            ):
                yield ""
            else:
                yield match.group(1).strip()
        return
    if text.startswith(("[", "{")):
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            for line in text.splitlines():
                if not line.strip():
                    continue
                try:
                    yield record(json.loads(line))
                except json.JSONDecodeError:
                    yield ""
            return
        if isinstance(obj, dict):
            obj = next(
                (
                    obj[k]
                    for k in ("records", "logs", "queries", "data")
                    if isinstance(obj.get(k), list)
                ),
                [obj],
            )
        for item in obj:
            yield record(item)
        return
    for sep in (",", "\t"):
        if sep in first and any(
            norm(col) in SQL_KEYS
            for col in next(csv.reader([first], delimiter=sep), [])
        ):
            try:
                for item in csv.DictReader(io.StringIO(text), delimiter=sep):
                    yield record(item)
            except csv.Error as exc:
                raise ValueError("日志 CSV 格式异常，请检查引号及字段长度") from exc
            return
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if all(
        re.match(
            r"^(select|with|insert|delete|update|create|drop|alter)\b",
            line,
            re.IGNORECASE,
        )
        for line in lines
    ):
        yield from lines
    else:
        yield text


def sources(req):
    text = req.content.lstrip("\ufeff").strip()
    if req.format == "SQL日志":
        for q in history(text):
            yield Source(q, req.format, req.name)
    elif req.format == "Python":
        for q in python_sql(text):
            yield Source(q, req.format, req.name)
    elif req.format == "SQL" or re.match(r"^(with|select)\b", text, re.IGNORECASE):
        yield Source(text, req.format, req.name)
    elif text.startswith("<"):
        yield from fine_report(req, text)
    else:
        yield from semantic_json(req, text)
