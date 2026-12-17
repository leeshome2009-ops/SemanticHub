"""Static FineReport form inspection. Never instantiate vendor classes or execute templates."""

import re
from collections import Counter, defaultdict
from hashlib import sha256

import sqlglot
from defusedxml.ElementTree import fromstring
from sqlglot import exp

from .importers import DYNAMIC, Source

CONTROLS = {
    "ComboBox",
    "ComboCheckBox",
    "DateEditor",
    "TextEditor",
    "NumberEditor",
    "DataControl",
    "CheckBox",
    "RadioGroup",
    "TreeComboBox",
    "ListEditor",
    "CheckBoxGroup",
    "TextArea",
    "Password",
    "TimeEditor",
}
BLOCKS = {"FormElementCase", "ElementCaseEditor"}
CHARTS = {"ChartEditor", "ChartCollection"}
GROUPERS = {
    "SummaryGrouper": "SUMMARY",
    "CustomGrouper": "GROUP",
    "MonoGrouper": "LIST",
}
FUNCTIONS = {
    "sum": "SUM",
    "average": "AVG",
    "avg": "AVG",
    "count": "COUNT",
    "min": "MIN",
    "max": "MAX",
    "date": "DATE",
}
EMPTY = {"", "无", "-1", "null", "none"}
REF = re.compile(
    r"=\s*([A-Z]{1,4}[1-9]\d{0,6})(?:\s*:\s*([A-Z]{1,4}[1-9]\d{0,6}))?", re.IGNORECASE
)
IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]{0,100}")


def kind(node):
    return (node.get("class") or node.tag).rsplit(".", 1)[-1]


def attr(node, *keys):
    if node is None:
        return ""
    return next((node.get(k).strip() for k in keys if node.get(k, "").strip()), "")


def value(node):
    if node is None:
        return ""
    return attr(node, "value", "text", "name") or (node.text or "").strip()


def first(node, *types):
    return next((n for n in node.iter() if n.tag in types or kind(n) in types), None)


def name(node):
    return (
        attr(node, "widgetName", "name")
        or value(node.find("WidgetName"))
        or attr(node.find("WidgetAttr"), "name")
        or value(node.find("Name"))
    )


def point(n):
    raw = attr(n, "c", "col", "column"), attr(n, "r", "row")
    if not all(re.fullmatch(r"[0-9]{1,6}", s) for s in raw):
        return None
    col, row = map(int, raw)
    x, letters = col + 1, ""
    while x:
        x, i = divmod(x - 1, 26)
        letters = chr(65 + i) + letters
    return (col, row, letters + str(row + 1))


def body_nodes(node):
    # Wrapper nodes are transparent. A tab's content is one direct child, not all descendants.
    skip = {
        "WidgetName",
        "WidgetAttr",
        "Attr",
        "Attributes",
        "Bounds",
        "Name",
        "Style",
        "Border",
        "LayoutAttr",
        "ShowIndex",
        "Background",
    }
    for child in node:
        if child.tag in skip:
            continue
        if child.tag in {"Widgets", "Children", "Cards", "Items"}:
            yield from body_nodes(child)
        else:
            yield child


def card_parts(node):
    """Do not borrow headings from the first nested card."""
    for child in node:
        k = kind(child)
        if k in {"WCardTitleLayout", "WCardTagLayout", "WCardLayout"}:
            yield child
        elif k != "WCardMainBorderLayout":
            yield from card_parts(child)


def header_for(pos, labels, stops):
    # Avoid banners, totals and captions belonging to a different data column.
    if pos:
        x, y, _ = pos
        for dx, dy in [(0, -1), (-1, 0)]:
            for n in range(1, 13):
                k = x + dx * n, y + dy * n
                if min(k) < 0 or k in stops:
                    break
                if k in labels:
                    return labels[k]
    return "", ""


def detail_projection(sql, dialect, evidence):
    """Prove a single detail source. Even a seemingly harmless LIMIT changes an aggregate."""
    if len(sql) > 50000 or not sql or DYNAMIC.search(sql):
        return None
    try:
        queries = sqlglot.parse(sql, read=dialect)
        if len(queries) != 1 or not isinstance(queries[0], exp.Select):
            return None
        tree = queries[0]
        clauses = [
            k
            for k, v in tree.args.items()
            if v and k not in {"expressions", "from", "from_"}
        ]
        if set(clauses) - {
            "where",
            "group",
            "having",
            "order",
            "limit",
            "offset",
            "distinct",
        } or tree.find(exp.Subquery):
            return None
        relation = tree.args.get("from_") or tree.args.get("from")
        if not relation or not isinstance(relation.this, exp.Table):
            return None
        src = relation.this
        if (
            not src
            or any(
                v and k not in {"this", "db", "catalog", "alias"}
                for k, v in src.args.items()
            )
            or not all(
                isinstance(p, exp.Identifier) and IDENT.fullmatch(p.name)
                for p in src.parts
            )
        ):
            return None
        if src.alias and (not IDENT.fullmatch(src.alias) or src.alias_column_names):
            return None
        table = ".".join(i.name for i in src.parts)
        if (
            len(tree.expressions) == 1
            and isinstance(tree.expressions[0], exp.Star)
            and not any(tree.expressions[0].args.values())
        ):
            return None if clauses else (table, None)
        fields = {}
        aggregates = {}
        for proj in tree.expressions:
            col = proj.unalias()
            if isinstance(col, (exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Count)):
                if (
                    not proj.alias
                    or col.expressions
                    or any(
                        v and k not in {"this", "big_int"} for k, v in col.args.items()
                    )
                ):
                    return None
                aggregates[proj.alias] = col.key.upper()
                col = col.this
            if (
                not isinstance(col, exp.Column)
                or col.db
                or col.catalog
                or col.table not in ("", src.alias_or_name)
                or not IDENT.fullmatch(col.name)
                or proj.alias_or_name in fields
            ):
                return None
            fields[proj.alias_or_name] = col.name
        if aggregates or clauses:
            # Dataset SQL can supply valuable lineage even when we must not
            # reconstruct or execute its filters or stack a second aggregate.
            for alias, physical in fields.items():
                evidence[alias] = {
                    "table": table,
                    "column": physical,
                    "aggregate": aggregates.get(alias),
                    "clauses": sorted(clauses),
                    "review": True,
                }
            return None
        return table, fields
    except (sqlglot.errors.SqlglotError, ValueError, RecursionError):
        return None


class FormInspector:
    def __init__(self, req):
        self.req = req
        self.sha = sha256(req.content.encode()).hexdigest()
        self.parameters = {}
        self.datasets = {}
        self.sources = {}
        self.upstream = {}
        self.components = []
        self.bindings = []
        self.warnings = []
        self.warning_count = 0
        self.paths = {}
        self.refs = []
        self.cells = defaultdict(list)
        self.blocks = defaultdict(list)
        self.ids = set()
        self.tabs = []

    def warn(self, code, path, detail=""):
        self.warning_count += 1
        if len(self.warnings) < 200:
            self.warnings.append({"code": code, "path": path, "detail": detail[:120]})

    def caption(self, node, path):
        if node is None:
            return ""
        text = attr(node, "text", "title", "value") or (node.text or "").strip()
        for item in node.iter():
            if not text and (
                kind(item) == "Label"
                or item.tag
                in {
                    "Label",
                    "Text",
                    "WidgetValue",
                    "Value",
                    "O",
                    "DisplayValue",
                    "LabelText",
                    "ButtonText",
                    "Attributes",
                    "Attr",
                }
            ):
                text = attr(item, "value", "text", "title") or (item.text or "").strip()
        if text.startswith("=") or DYNAMIC.search(text):
            self.warn("DYNAMIC_TITLE", path)
            return ""
        return text[:100]

    def parameter(self, node, path, source):
        key = attr(node, "parameter", "paramName") or name(node)
        if (
            not key
            or key.lower().startswith("title_")
            or name(node).lower().startswith("title_")
        ):
            return
        d = self.parameters.setdefault(
            key,
            {"name": key, "type": "", "multi": False, "range": False, "sources": []},
        )
        attrs = [
            node,
            node.find("Attr"),
            node.find("Attributes"),
            node.find("WidgetAttr"),
        ]
        typ = next(
            (
                attr(a, "dataType", "valueType", "type")
                for a in attrs
                if attr(a, "dataType", "valueType", "type")
            ),
            "",
        )
        if typ and d["type"] and typ != d["type"]:
            self.warn("PARAMETER_TYPE_CONFLICT", path, key)
        d["type"] = d["type"] or typ
        for flag, keys in (
            ("multi", ("multi", "multiple", "multiSelect", "isMultiSelect")),
            ("range", ("range", "isRange")),
        ):
            d[flag] |= any(
                attr(a, *keys).lower() in {"1", "true", "yes"} for a in attrs
            )
        d["sources"].append(
            {
                "source": source,
                "path": path,
                "id": attr(node, "id", "widgetId")
                or attr(node.find("WidgetAttr"), "id"),
                "type": typ,
                "control": kind(node),
            }
        )

    def declare(self, node, path):
        for i, ds in enumerate(node.iter("TableData")):
            key = name(ds)
            if not key or len(key) > 200:
                self.warn("UNNAMED_DATASET", path)
                continue
            queries = list(ds.iter("Query"))
            if key in self.datasets:
                self.warn("DUPLICATE_DATASET", path, key)
                self.sources[key] = None
                self.upstream.pop(key, None)
            else:
                self.datasets[key] = {"name": key, "declared": True, "observed": False}
                self.sources[key] = (
                    detail_projection(
                        value(queries[0]),
                        self.req.dialect,
                        self.upstream.setdefault(key, {}),
                    )
                    if len(queries) == 1 and not len(queries[0])
                    else None
                )
            for n, p in enumerate(ds.iter("Parameter")):
                self.parameter(p, f"{path}/{i}/{n}", "dataset/" + key)

    def visit(self, node, path="0", tabs=(), caption="", panel=False):
        k = kind(node)
        if node.tag == "TableDataMap":
            return
        if node.tag in {"Parameters", "TemplateParameters"}:
            for i, p in enumerate(node.iter("Parameter")):
                self.parameter(p, f"{path}/{i}", "template")
            return
        if k == "WCardMainBorderLayout":
            parts = list(card_parts(node))
            box = next((x for x in parts if kind(x) == "WCardLayout"), None)
            bar = next((x for x in parts if kind(x) != "WCardLayout"), None)
            labels = (
                [
                    self.caption(c, path)
                    for c in bar.iter()
                    if kind(c) == "CardSwitchButton"
                ]
                if bar is not None
                else []
            )
            if box is None:
                self.warn("MISSING_CARDS", path)
            else:
                cards = list(body_nodes(box))
                idx = (
                    attr(box, "showIndex", "selectedIndex")
                    or attr(box.find("Attr"), "showIndex")
                    or value(box.find("ShowIndex"))
                    or attr(node, "showIndex")
                    or "0"
                )
                if len(labels) != len(cards):
                    self.warn("TAB_COUNT_MISMATCH", path)
                    labels = [""] * len(cards)
                if not cards:
                    self.warn("EMPTY_LAYOUT", path)
                if not idx.isdecimal() or len(idx) > 5 or int(idx) >= len(cards):
                    self.warn("INVALID_SHOW_INDEX", path)
                    idx = ""
                for i, card in enumerate(cards):
                    tab = {
                        "container": path,
                        "index": i,
                        "title": labels[i] or None,
                        "selected": str(i) == idx,
                    }
                    self.tabs.append(tab)
                    self.visit(card, f"{path}/t{i}", tabs + (tab,), caption, panel)
                return
        if k == "WTitleLayout":
            children = list(body_nodes(node))

            def is_title(c):
                return (
                    c.tag.lower() in {"title", "titleboundswidget", "titlewidget"}
                    or attr(c, "role").lower() == "title"
                    or (
                        c.tag.lower() not in {"body", "bodyboundswidget"}
                        and kind(c) == "Label"
                    )
                )

            titles = [
                c
                for c in children
                if is_title(c)
                or (
                    kind(c) == "BoundsWidget"
                    and first(c, "Label") is not None
                    and not first_content(c)
                )
            ]
            bodies = [c for c in children if c not in titles]
            if not bodies:
                self.warn("MISSING_BODY" if children else "EMPTY_LAYOUT", path)
            title = self.caption(titles[0], path) if len(titles) == 1 else ""
            for i, c in enumerate(bodies):
                self.visit(c, f"{path}/b{i}", tabs, title, panel)
            return
        if k in CONTROLS or k in BLOCKS | CHARTS:
            explicit = attr(node, "id", "widgetId") or attr(
                node.find("WidgetAttr"), "id"
            )
            cid = explicit or name(node)
            scope = tuple((t["container"], t["index"]) for t in tabs)
            if explicit and (scope, explicit, k) in self.ids:
                if k in BLOCKS:
                    # An explicit reference cannot uniquely identify a duplicated block.
                    self.blocks[scope, cid].append(path)
                self.warn("DUPLICATE_COMPONENT", path, cid)
                return
            self.ids.add((scope, explicit, k))
            if len(cid) > 200:
                raise ValueError("FRM 组件标识过长")
            if k in CONTROLS:
                self.parameter(node, path, "panel" if panel else "form")
                return
            if len(self.components) >= 1500 or len(tabs) > 16:
                raise ValueError("FRM 组件过多或页签嵌套过深")
            part = {
                "id": cid or path,
                "type": k,
                "path": path,
                "title": caption or None,
                "tabs": tabs,
            }
            self.components.append(part)
            self.paths[path] = part
            if k in BLOCKS:
                self.blocks[scope, cid or path].append(path)
                self.block(node, path)
                charts = [x for x in node.iter() if kind(x) == "ChartEditor"] or list(
                    node.iter("ChartCollection")
                )
                for i, chart in enumerate(charts):
                    self.chart(chart, path, scope, path, f"embedded/{i}")
            else:
                self.chart(node, path, scope)
            return
        if k in {
            "Label",
            "CardSwitchButton",
            "Button",
            "Title",
            "TableData",
            "Name",
            "WidgetName",
            "WidgetAttr",
            "Attributes",
            "Attr",
            "Style",
            "Bounds",
        }:
            return
        if (
            node.tag in {"Widget", "InnerWidget", "Layout", "body", "Container"}
            and node.get("class")
            and not k.endswith("Layout")
            and k not in {"BoundsWidget", "ParaContainer"}
            and not first_content(node)
        ) or (len(node) == 0 and k.endswith(("Editor", "Widget", "Control"))):
            self.warn("UNKNOWN_WIDGET", path, k)
        for i, c in enumerate(node):
            self.visit(
                c,
                f"{path}/{i}",
                tabs,
                caption,
                panel or node.tag == "ParaContainer" or k == "ParaContainer",
            )

    def function(self, raw, path):
        key = raw.rsplit(".", 1)[-1].lower().removesuffix("function")
        if key in EMPTY:
            return ""
        if key not in FUNCTIONS:
            self.warn("UNKNOWN_FUNCTION", path, raw)
            return "UNKNOWN"
        return FUNCTIONS[key]

    def add(self, path, ds, column, usage, alias="", fn="", **extra):
        if len(self.bindings) >= 3000:
            raise ValueError("FRM 字段绑定过多，请拆分表单")
        if any(len(x) > 200 for x in [ds, column, extra.get("ordinal", "")]):
            self.warn("OVERSIZE_BINDING", path)
            return
        if not ds or (column.lower() in EMPTY and not extra.get("ordinal")):
            self.warn("INCOMPLETE_BINDING", path)
            return
        if ds not in self.datasets:
            self.datasets[ds] = {"name": ds, "declared": False, "observed": True}
            self.warn("UNDECLARED_DATASET", path, ds)
        self.datasets[ds]["observed"] = True
        if (
            alias.startswith("=")
            or DYNAMIC.search(alias)
            or alias in {"合计", "小计", "总计", "汇总"}
        ):
            alias = ""
        item = dict(
            component=path,
            dataset=ds,
            column=column,
            usage=usage,
            alias=alias[:100],
            function=fn,
            **extra,
        )
        self.bindings.append(item)
        return item

    def block(self, node, path):
        headers = {}
        stops = set()
        data = []
        for c in node.iter():
            if c.tag not in {"C", "CellElement", "Cell"}:
                continue
            pos = point(c)
            obj = first(c, "O", "DSColumn")
            if obj is None:
                continue
            t = attr(obj, "t", "type") or kind(obj)
            if t == "DSColumn":
                data.append((obj, pos))
                if pos:
                    stops.add(pos[:2])
            elif pos and t in {"S", "String"} and attr(c, "cs", "colSpan") in {"", "1"}:
                label = value(obj)
                if (
                    label
                    and len(label) <= 100
                    and not label.startswith("=")
                    and not DYNAMIC.search(label)
                    and label.casefold()
                    not in {"合计", "总计", "小计", "汇总", "total", "subtotal"}
                    and not re.fullmatch(r"[0-9.,% +/-]+", label)
                ):
                    headers[pos[:2]] = (label, pos[2])
            elif t in {"F", "Formula"}:
                if pos:
                    stops.add(pos[:2])
                self.warn("FORMULA_REVIEW", path, pos[2] if pos else "")
        if not data:
            self.warn("NO_DATA_COLUMNS", path)
        for obj, pos in data:
            a = first(obj, "Attributes", "Attr")
            ds = attr(a, "dsName", "ds", "dataset") or attr(obj, "dsName", "ds")
            column = (
                attr(a, "columnName", "fieldName")
                or attr(obj, "columnName")
                or attr(first(obj, "TableDataColumn", "Column"), "name", "columnName")
            )
            ordinal = (
                ""
                if column
                else attr(a, "column", "columnIndex", "index")
                or attr(first(obj, "TableDataColumn", "Column"), "index", "column")
            )
            if ordinal:
                self.warn("ORDINAL_COLUMN", path, ordinal)
            g = first(obj, "RG", "Grouper", *GROUPERS, "FunctionGrouper")
            raw = kind(g) if g is not None else ""
            usage = GROUPERS.get(raw, "UNKNOWN")
            if raw == "FunctionGrouper":
                mode = attr(g, "divideMode") or attr(
                    first(g, "Attr", "Attributes"), "divideMode"
                )
                usage = (
                    "LIST"
                    if mode in {"1", "LIST_MODE"}
                    else "GROUP"
                    if mode
                    else "UNKNOWN"
                )
            if usage == "UNKNOWN":
                self.warn("UNKNOWN_GROUPER", path, raw)
            fn_node = first(obj, "FN", "Function")
            fn_raw = (
                (attr(fn_node, "class") or value(fn_node) or attr(g, "function"))
                if usage == "SUMMARY"
                else ""
            )
            fn = self.function(fn_raw, path)
            if usage == "SUMMARY" and not fn:
                self.warn("MISSING_FUNCTION", path)
            x, y, cell = pos or (None, None, "")
            if not pos:
                self.warn("MISSING_COORDINATE", path)
            alias, header = header_for(pos, headers, stops)
            binding = self.add(
                path,
                ds,
                column,
                usage,
                alias,
                fn,
                origin="CELL",
                cell=cell,
                column0=x,
                row0=y,
                header=header,
                ordinal=ordinal,
                grouper=raw,
                function_class=fn_raw[:160],
            )
            if cell and binding:
                self.cells[path, cell].append(binding)

    def chart(self, node, path, scope, owner=None, prefix="chart"):
        definitions = [d for d in node.iter() if kind(d).endswith("Definition")]
        if not definitions:
            self.warn("NO_CHART_DEFINITION", path)
        for i, d in enumerate(definitions):
            location = f"{prefix}/{i}"
            typ = kind(d)
            if typ == "ReportDataDefinition":
                target = attr(d, "blockId", "reportName", "elementCase") or attr(
                    node, "blockId"
                )
                refs = [
                    s.strip()
                    for n in d.iter()
                    for s in [n.text or "", *n.attrib.values()]
                    if s.strip().startswith("=")
                ]
                if not refs:
                    self.warn("LITERAL_ONLY", path, location)
                for ref in refs:
                    self.refs.append((path, scope, owner, target, ref, location))
                continue
            table = first(d, "TableData", "NameTableData")
            ds = (name(table) if table is not None else "") or attr(
                d, "dsName", "dataset"
            )
            if typ not in {"MoreNameCDDefinition", "OneValueCDDefinition"}:
                self.warn("UNSUPPORTED_DEFINITION", path, typ + " " + ds)
                continue
            slots = 0
            if len(ds) > 200:
                self.warn("OVERSIZE_BINDING", path)
                continue
            for slot, n in enumerate(d.iter()):
                if n.tag not in {
                    "CategoryName",
                    "SeriesName",
                    "ChartSummaryColumn",
                    "ValueName",
                    "ValueColumn",
                }:
                    continue
                column = value(n)
                if column.lower() in EMPTY:
                    continue
                slots += 1
                category = n.tag in {"CategoryName", "SeriesName"}
                raw = attr(n, "function", "dataFunction") or value(
                    first(n, "FN", "DataFunction")
                )
                if not raw and not category and typ == "OneValueCDDefinition":
                    raw = attr(d, "dataFunction") or value(first(d, "DataFunction"))
                fn = self.function(raw, path) if not category else ""
                self.add(
                    path,
                    ds,
                    column,
                    "GROUP" if category else "SUMMARY" if fn else "LIST",
                    attr(n, "customName", "alias"),
                    fn,
                    origin="CHART_DIRECT",
                    definition=typ,
                    location=f"{location}/{slot}",
                    function_class=raw[:160],
                )
            if not slots:
                self.warn("NO_CHART_COLUMNS", path, typ)

    def resolve(self):
        for path, scope, owner, target, ref, location in self.refs:
            blocks = self.blocks.get((scope, target), []) if target else []
            block = (
                owner
                if not target
                else blocks[0]
                if len(blocks) == 1 and owner in (None, blocks[0])
                else None
            )
            match = REF.fullmatch(ref)
            if not block or not match:
                self.warn("CHART_REF_UNRESOLVED", path, location)
                continue
            for address in dict.fromkeys(match.groups()):
                if not address:
                    continue
                found = self.cells.get((block, address.upper()), [])
                if len(found) != 1:
                    self.warn("CHART_REF_UNRESOLVED", path, address)
                    continue
                if len(self.bindings) >= 3000:
                    raise ValueError("FRM 字段绑定过多，请拆分表单")
                self.bindings.append(
                    dict(
                        found[0],
                        component=path,
                        source_block=block,
                        location=location,
                        origin="CHART_RESOLVED",
                    )
                )

    def proposal(self, term, assets):
        from .extract import candidates

        ds, col, fn = term["dataset"], term["column"], term["function"]
        src = self.sources.get(ds)
        if not src or fn not in {"SUM", "AVG", "MIN", "MAX", "COUNT"}:
            return
        table, projection = src
        physical = projection.get(col) if projection is not None else col
        if not physical or not IDENT.fullmatch(physical):
            return
        key = sha256(f"{ds}\0{col}\0{fn}".encode()).hexdigest()[:8]
        code = f"frm_{physical[:50]}_{fn.lower()}_{key}"
        names = term["aliases"]
        label = names[0] if names else f"{col} ({fn})"
        entry = Source(
            "",
            self.req.format,
            self.req.name,
            ds,
            fields={code: {"name": label[:60], "aliases": names[1:21]}},
        )
        expr = exp.func(fn, exp.column(physical)).as_(code)
        tree = exp.select(expr).from_(exp.to_table(table))
        info = {
            "container": self.req.name,
            "dataset": ds[:160],
            "dialect": self.req.dialect,
            "frequency": len(term["bindings"]),
            "template_id": self.sha[:16],
            "masked": True,
        }
        result = candidates(tree, entry, assets, info)[0]
        if result["sources"] and not any(
            c["name"] == physical for c in assets[result["sources"][0]]["columns"]
        ):
            self.warn("SOURCE_COLUMN_MISMATCH", term["component"], physical)
            return
        trace = []
        for i in term["bindings"][:12]:
            b = self.bindings[i]
            p = self.paths[b["component"]]
            tabs = " / ".join(t["title"] or f"#{t['index'] + 1}" for t in p["tabs"])
            trace.append(
                f"{tabs} · {p['id']} ({p['path']}) · {b.get('location', '')} {b.get('cell', '')}"
            )
        result["evidence"] = (
            f"FRM {self.sha[:16]} · {ds}.{col} → {table}.{physical} · {fn}\n"
            + "\n".join(trace)
        )[:3900]
        result["warnings"].append("按报表绑定推导，请核对筛选、粒度、单位与权限。")
        term["lineage"] = {"table": table, "column": physical}
        term["candidate"] = code
        return result

    def result(self, assets):
        self.resolve()
        fields = {}
        terms = {}
        for i, b in enumerate(self.bindings):
            k = b["dataset"], b["column"], b.get("ordinal", "")
            f = fields.setdefault(
                k,
                {
                    "dataset": k[0],
                    "column": k[1],
                    "ordinal": k[2],
                    "usages": [],
                    "functions": [],
                    "aliases": [],
                    "bindings": [],
                },
            )
            f["bindings"].append(i)
            for prop in ("alias", "function"):
                values = f["aliases" if prop == "alias" else "functions"]
                if b[prop] and b[prop] not in values:
                    values.append(b[prop])
            if b["usage"] not in f["usages"]:
                f["usages"].append(b["usage"])
            if b["usage"] != "SUMMARY" or not k[1]:
                continue
            fn = b["function"]
            term = terms.setdefault(
                (*k, fn, b.get("function_class") if fn == "UNKNOWN" else ""),
                {
                    "dataset": k[0],
                    "column": k[1],
                    "function": fn,
                    "aliases": [],
                    "bindings": [],
                    "component": b["component"],
                },
            )
            if b["alias"] and b["alias"] not in term["aliases"]:
                term["aliases"].append(b["alias"])
            term["bindings"].append(i)
        for field in fields.values():
            source = self.sources.get(field["dataset"])
            upstream = self.upstream.get(field["dataset"], {}).get(field["column"])
            if upstream:
                field["lineage"] = upstream
                self.warn(
                    "DATASET_SQL_REVIEW",
                    self.bindings[field["bindings"][0]]["component"],
                    field["column"],
                )
            if field["column"] and source:
                table, projection = source
                col = (
                    projection.get(field["column"])
                    if projection is not None
                    else field["column"]
                )
                if col and IDENT.fullmatch(col):
                    field["lineage"] = {"table": table, "column": col}
        proposals = []
        reasons = Counter()
        for term in terms.values():
            item = self.proposal(term, assets)
            if item:
                proposals.append(item)
            else:
                reasons["汇总函数或来源列需人工核实"] += 1
                self.warn("LINEAGE_REVIEW", term["component"], term["column"])
        if not self.components:
            self.warn("NO_SUPPORTED_COMPONENTS", "0")
        status = (
            "UNSUPPORTED"
            if not self.components and not self.parameters
            else "PARTIAL"
            if self.warning_count
            else "OK"
        )
        n = len(proposals)
        form = {
            "parser": "frm-xml/1",
            "sha256": self.sha,
            "status": status,
            "tabs": self.tabs,
            "components": self.components,
            "bindings": self.bindings,
            "fields": list(fields.values()),
            "metric_terms": list(terms.values()),
            "datasets": list(self.datasets.values()),
            "parameters": list(self.parameters.values()),
            "warnings": self.warnings,
            "warning_count": self.warning_count,
        }
        return {
            "form": form,
            "candidates": proposals[:100],
            "reasons": dict(reasons),
            "skipped": sum(reasons.values()),
            "stats": {
                "total": len(terms),
                "accepted": n,
                "unique": n,
                "duplicates": 0,
                "metrics": n,
                "truncated": max(0, n - 100),
            },
        }


def first_content(node):
    return first(node, *BLOCKS, *CHARTS, *CONTROLS) is not None


def inspect_xml(text, req, assets):
    root = fromstring(text, forbid_dtd=True)
    if root.tag.rsplit("}", 1)[-1] not in {"Form", "FormBook"}:
        return None
    depth = {root: 0}
    for node in root.iter():
        if depth[node] > 80 or len(depth) > 20000:
            raise ValueError("FRM 超出布局深度或节点限制")
        node.tag = node.tag.rsplit("}", 1)[-1]
        if len(node.tag) > 160 or len(node.get("class", "")) > 300:
            raise ValueError("FRM 类型标识过长")
        depth.update((child, depth[node] + 1) for child in node)
    inspector = FormInspector(req)
    # The declaration map may follow the widgets in the document.
    for i, m in enumerate(root.iter("TableDataMap")):
        inspector.declare(m, f"ds/{i}")
    inspector.visit(root)
    return inspector.result(assets)
