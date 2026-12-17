"""Opt-in dictionary extraction from approved views. Credentials stay on the collector host."""

import argparse
import json
import os
import re
import sys
from contextlib import closing
from pathlib import Path

from app.bootstrap import PRIVATE, Bundle, Member
from collector import ENGINES, connect


def extract(bundle, engine, db, roles, limit=100):
    if len({(s.source, s.engine) for s in bundle.snapshots}) != 1:
        raise ValueError("single source required")
    if not 1 <= limit <= 500:
        raise ValueError("limit")
    tables = {
        t.code: t for s in bundle.snapshots if s.engine == engine for t in s.tables
    }
    quote = '"' if engine in ("SQLite", "PostgreSQL") else "`"

    def ident(s):
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", s):
            raise ValueError("identifier")
        return quote + s + quote

    def table(s):
        if s not in tables or not 1 <= len(s.split(".")) <= 3:
            raise ValueError("unapproved table")
        return ".".join(ident(part) for part in s.split("."))

    def field(t, k):
        col = next((x for x in tables[t].columns if x.name == k), None)
        if not col or PRIVATE.search(k) or PRIVATE.search(col.comment):
            raise ValueError("sensitive field")
        return ident(k)

    def rows(sql):
        if engine == "ClickHouse":
            return db.query(sql, settings={"join_use_nulls": 1}).result_rows
        with closing(db.cursor()) as cur:
            cur.execute(sql)
            return cur.fetchall()

    out = bundle.model_copy(deep=True)
    stats = []
    for d in out.dimensions:
        if d.fact not in tables:
            raise ValueError("source mismatch")
        fact = table(d.fact)
        key = field(d.fact, d.column)
        if d.lookup:
            sep = d.lookup
            dim = table(sep.table)
            fk = field(sep.table, sep.key)
            label = field(sep.table, sep.label)
            # Check every referenced key has one and only one non-null label.
            # Deduplicate fact keys before joining the dictionary.
            sql = f"""SELECT x.k, MIN(y.title), COUNT(y.k), COUNT(y.title)
                FROM (SELECT DISTINCT {key} AS k FROM {fact}) x LEFT JOIN
                (SELECT {fk} AS k, {label} AS title FROM {dim}) y ON x.k=y.k
                GROUP BY x.k LIMIT {limit + 1}"""
            values = rows(sql)
            if any(
                k is None or name is None or count != 1 or valid != 1
                for k, name, count, valid in values
            ):
                raise ValueError("non-unique or missing mapping")
        else:
            values = rows(f"SELECT DISTINCT {key} FROM {fact} LIMIT {limit + 1}")
        if len(values) > limit or not values:
            raise ValueError("empty or excessive cardinality")
        old = {m.code: m for m in d.members}
        members = []
        for row in values:
            if row[0] is None:
                raise ValueError("null key")
            code = str(row[0]).strip()
            prior = old.get(code)
            name = str(row[1]).strip() if d.lookup else prior.name if prior else code
            members.append(
                Member(
                    code=code,
                    name=name,
                    aliases=prior.aliases if prior else [],
                    parent=prior.parent if prior else None,
                    roles=prior.roles if prior else roles,
                )
            )
        d.members = sorted(members, key=lambda m: m.code)
        stats.append((d.code, len(members)))
    return Bundle.model_validate(out.model_dump()), stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, choices=ENGINES)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument(
        "--allow", action="append", choices=["editor", "agent", "viewer"]
    )
    opts = parser.parse_args()
    try:
        bundle = Bundle.model_validate_json(opts.input.read_text(encoding="utf-8"))
        if len({s.source for s in bundle.snapshots}) != 1:
            raise ValueError("single source required")
        with closing(
            connect(opts.engine, json.loads(os.environ["HUB_CONNECTION"]))
        ) as db:
            pack, stats = extract(
                bundle, opts.engine, db, opts.allow or ["admin"], opts.limit
            )
        with os.fdopen(
            os.open(opts.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
            "w",
            encoding="utf-8",
        ) as file:
            file.write(pack.model_dump_json(indent=2))
        for code, count in stats:
            print(code, count)
    except Exception as exc:  # noqa: BLE001 - drivers use different exception hierarchies
        sys.exit(
            f"{type(exc).__name__} · 提取失败。检查只读授权、字段、映射唯一性、空值、基数上限和输出文件是否已存在。"
        )


if __name__ == "__main__":
    main()
