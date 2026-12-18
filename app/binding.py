"""Static catalog binding. Expressions are never sent to a database."""

from functools import lru_cache

from sqlglot import errors, exp, parse


def fields(asset, catalog):
    if asset["kind"] != "metric":
        return {}
    inputs = {}
    for source in asset["sources"]:
        a = catalog[source]
        for field in (
            [c["name"] for c in a["columns"]] if a["kind"] == "table" else [source]
        ):
            inputs.setdefault(field.casefold(), []).append(source)
    for column in asset.get("dimension_columns", {}).values():
        matches = [
            s
            for s in asset["sources"]
            for c in catalog[s].get("columns", [])
            if column.casefold()
            in {c["name"].casefold(), (s + "." + c["name"]).casefold()}
        ]
        if len(matches) != 1:
            raise ValueError(f"维度列 {column} 未绑定或不唯一，请核对映射")
    result = {k: [] for k in asset["sources"]}
    for text in [asset["formula"], asset.get("filters"), asset.get("time_field")]:
        if not text:
            continue
        for name, full, qualified in _references(text):
            matches = inputs.get(full.casefold()) or inputs.get(name.casefold(), [])
            if qualified and not inputs.get(full.casefold()):
                qualifier = full.rsplit(".", 1)[0].casefold()
                matches = [
                    s
                    for s in matches
                    if s.casefold() == qualifier
                    or s.casefold().endswith("." + qualifier)
                ]
            if len(matches) != 1:
                raise ValueError(
                    f"字段 {full} 未绑定或不唯一，请核对来源并使用表名限定字段"
                )
            used = result[matches[0]]
            if name not in used:
                used.append(name)
    return result


@lru_cache(maxsize=2048)
def _references(text):
    """Reuse only parsed identifiers. Bind to the current authorized schema on every call."""
    try:
        exprs = parse(text, read="mysql")
        if (
            len(exprs) != 1
            or not exprs[0]
            or any(
                isinstance(n, (exp.Query, exp.DDL, exp.DML, exp.Command, exp.Alias))
                for n in exprs[0].walk()
            )
        ):
            raise ValueError("请填写单个表达式，不接受语句、子查询或输出别名")
    except errors.SqlglotError as exc:
        raise ValueError("表达式无法解析，请检查计算逻辑及筛选条件") from exc
    return tuple(
        (c.name, ".".join(p.name for p in c.parts), bool(c.table))
        for c in exprs[0].find_all(exp.Column)
    )
