"""Read a single schema's catalog on a trusted network; never read business rows."""

import argparse
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from app.model import Snapshot

ENGINES = ("Hive", "StarRocks", "ClickHouse", "PostgreSQL", "MySQL", "SQLite")


def column(name, kind, comment=""):
    return {"name": name, "type": kind or "UNKNOWN", "comment": comment or ""}


def connect(engine, options):
    if engine == "SQLite":
        return sqlite3.connect(
            Path(options["database"]).resolve().as_uri() + "?mode=ro", uri=True
        )
    if engine == "PostgreSQL":
        import psycopg

        return psycopg.connect(**options)
    if engine in ("StarRocks", "MySQL"):
        import pymysql

        return pymysql.connect(**options)
    if engine == "Hive":
        from pyhive import hive

        return hive.Connection(**options)
    if engine == "ClickHouse":
        import clickhouse_connect

        return clickhouse_connect.get_client(**options)
    raise ValueError("unknown engine")


def collect(engine, client, schema, requested=()):
    if not re.fullmatch(r"[a-zA-Z_][\w$-]*", schema):
        raise ValueError("unsupported schema")
    tables = {}

    def add(table, field, kind, comment=None, description=None):
        if requested and table not in requested:
            return
        entry = tables.setdefault(
            table,
            {
                "code": f"{schema}.{table}",
                "name": table,
                "description": description or "",
                "columns": [],
            },
        )
        entry["columns"].append(column(field, kind, comment))

    if engine == "ClickHouse":
        sql = """SELECT table, name, type, comment FROM system.columns
               WHERE database = {db:String} ORDER BY table, position"""
        for row in client.query(sql, parameters={"db": schema}).result_rows:
            add(*row)
    elif engine == "SQLite":
        for (name,) in client.execute(
            "SELECT name FROM sqlite_schema WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ):
            for field, kind in client.execute(
                "SELECT name,type FROM pragma_table_info(?) ORDER BY cid", (name,)
            ):
                add(name, field, kind)
    elif engine == "Hive":
        with closing(client.cursor()) as cur:
            cur.execute(f"SHOW TABLES IN `{schema}`")
            names = [row[0] for row in cur.fetchall()]
            for name in names:
                if requested and name not in requested:
                    continue
                if not re.fullmatch(r"[a-zA-Z_][\w$-]*", name):
                    raise ValueError("unsupported table")
                cur.execute(f"DESCRIBE `{schema}`.`{name}`")
                seen = set()
                for field, kind, comment, *_ in cur.fetchall():
                    field = (field or "").strip()
                    if not field or field.startswith("#") or field in seen:
                        continue
                    seen.add(field)
                    add(name, field, kind, comment)
    else:
        sql = """SELECT c.table_name,c.column_name,c.column_type,c.column_comment,t.table_comment
               FROM information_schema.columns c
               LEFT JOIN information_schema.tables t ON t.table_schema=c.table_schema AND t.table_name=c.table_name
               WHERE c.table_schema=%s ORDER BY c.table_name,c.ordinal_position"""
        if engine == "PostgreSQL":
            sql = """SELECT t.relname, a.attname, pg_catalog.format_type(a.atttypid,a.atttypmod),
                   col_description(t.oid,a.attnum),obj_description(t.oid,'pg_class')
                   FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
                   JOIN pg_attribute a ON a.attrelid=t.oid
                   WHERE n.nspname=%s AND a.attnum>0 AND NOT a.attisdropped
                   AND t.relkind IN ('r','p','v','m','f') AND has_column_privilege(t.oid,a.attnum,'SELECT')
                   ORDER BY t.relname,a.attnum"""
        with closing(client.cursor()) as cur:
            cur.execute(sql, (schema,))
            for row in cur.fetchall():
                add(*row)
    if set(requested) - tables.keys():
        raise ValueError("requested table not found")
    return list(tables.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, choices=ENGINES)
    for k in ("source", "domain", "schema"):
        parser.add_argument("--" + k, required=True)
    parser.add_argument(
        "--table", action="append", default=[], help="repeat to restrict the collection"
    )
    parser.add_argument("--level", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        options = json.loads(os.environ["HUB_CONNECTION"])
        with closing(connect(args.engine, options)) as conn:
            tables = collect(args.engine, conn, args.schema, args.table)
        data = Snapshot(
            source=args.source,
            engine=args.engine,
            domain=args.domain,
            level=args.level,
            tables=tables,
        )
        args.output.write_text(data.model_dump_json(indent=2), encoding="utf-8")
        print(f"{len(tables)} tables written to {args.output}")
    except Exception as exc:  # noqa: BLE001 - drivers have different exception classes
        # Driver messages may contain hostnames and connection details.
        sys.exit(
            f"{type(exc).__name__}: 采集失败，请核对驱动、HUB_CONNECTION、库表范围、权限和快照格式。"
        )


if __name__ == "__main__":
    main()
