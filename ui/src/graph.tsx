import { useMemo, useEffect, useRef, useState } from "react";
import {
  Plus,
  Minus,
  X,
  Maximize2,
  Minimize2,
  Scan,
  ChevronDown,
  SlidersHorizontal,
  Download,
  ArrowRight,
  Layers,
  Network,
  TableProperties,
  Bot,
  ArrowUpRight,
  Trash2,
  Focus,
} from "lucide-react";
import {
  Asset,
  Edge,
  useHub,
  kinds,
  Kind,
  Head,
  Empty,
  Avatar,
  Picker,
  SymbolBox,
  Name,
  time,
  Code,
  State,
  Field,
  Dialog,
  download,
  api,
  Pager,
  useRead,
  type Details,
  HubContext,
} from "./base";

export function Info({ a, full = false }: { a: Asset; full?: boolean }) {
  const { all, inspect } = useHub();
  return (
    <>
      <div className="info-title">
        <SymbolBox kind={a.kind} />
        <div>
          <h3>{a.name}</h3>
          <span>{a.code}</span>
        </div>
        {a.version > 0 && <State a={a} />}
      </div>
      <div className="info-block">
        <h4>基本信息</h4>
        <dl>
          <dt>资产类型</dt>
          <dd>{a.kind === "metric" ? a.metric_type : kinds[a.kind].name}</dd>
          <dt>业务域</dt>
          <dd>{a.domain}</dd>
          <dt>负责人</dt>
          <dd>
            <Avatar name={a.owner} />
            {a.owner}
          </dd>
          {a.unit && (
            <>
              <dt>计量单位</dt>
              <dd>{a.unit}</dd>
            </>
          )}
          {full && (
            <>
              <dt>安全等级</dt>
              <dd>L{a.level}</dd>
              <dt>数据来源</dt>
              <dd>{a.engine || a.origin}</dd>
              {a.grain && (
                <>
                  <dt>统计粒度</dt>
                  <dd>{a.grain}</dd>
                </>
              )}
              {a.version > 0 && (
                <>
                  <dt>当前版本</dt>
                  <dd>v{a.version}</dd>
                </>
              )}
            </>
          )}
          {full && a.time_field && (
            <>
              <dt>时间字段</dt>
              <dd>{a.time_field}</dd>
            </>
          )}
          {a.updated && (
            <>
              <dt>更新时间</dt>
              <dd>{time(a.updated)}</dd>
            </>
          )}
        </dl>
      </div>
      <div className="info-block">
        <h4>业务定义</h4>
        <p>{a.description || "暂无描述"}</p>
        {!!a.aliases.length && (
          <>
            <h4>同义词</h4>
            <div className="tags">
              {a.aliases.map((t) => (
                <span key={t}>{t}</span>
              ))}
            </div>
          </>
        )}
        {a.formula && (
          <>
            <h4>计算逻辑</h4>
            <Code
              text={a.formula + (a.filters ? "\nWHERE " + a.filters : "")}
            />
          </>
        )}
        {!!a.dimensions?.length && (
          <>
            <h4>分析维度</h4>
            <div className="tags">
              {a.dimensions.map((d) => (
                <span key={d}>
                  {d}
                  {a.dimension_columns?.[d]
                    ? " · " + a.dimension_columns[d]
                    : ""}
                </span>
              ))}
            </div>
          </>
        )}
        {!!a.sources?.length && (
          <>
            <h4>依赖来源</h4>
            {a.sources.map((s) => (
              <button
                type="button"
                className="textlink"
                key={s}
                onClick={() => inspect(s)}
              >
                {all[s]?.name || s}
                <ArrowUpRight size={14} />
              </button>
            ))}
          </>
        )}
        {a.columns && (
          <>
            <h4>字段信息 · {a.columns.length}</h4>
            {a.columns.map((c) => (
              <div key={c.name} className="field-row">
                <span>
                  {c.name}
                  <small>{c.type}</small>
                </span>
                <span>{c.comment}</span>
              </div>
            ))}
          </>
        )}
        {full && a.evidence && (
          <>
            <h4>逆向解析依据</h4>
            {a.provenance && (
              <p className="hint">
                {[
                  a.provenance.container,
                  a.provenance.dataset,
                  a.provenance.dialect,
                  a.provenance.template_id &&
                    "模板 " +
                      a.provenance.template_id +
                      " · " +
                      a.provenance.frequency +
                      " 次",
                ]
                  .filter(Boolean)
                  .join(" / ")}
              </p>
            )}
            <Code text={a.evidence} />
          </>
        )}
      </div>
    </>
  );
}
const pair: Record<string, [Kind, Kind] | undefined> = {
  计算因子: ["metric", "metric"],
  影响因素: ["metric", "metric"],
  分析维度: ["dimension", "metric"],
  报表引用: ["metric", "report"],
  服务引用: ["metric", "service"],
  数据集引用: ["metric", "dataset"],
  主题引用: ["metric", "topic"],
  术语解释: ["term", "metric"],
  业务关联: undefined,
};
function NewLink({ item }: { item: Asset }) {
  const { mutate } = useHub();
  const root = item.code;
  const [all, add] = useState<Record<string, Asset>>({ [root]: item });
  const [type, change] = useState("业务关联"),
    [src, setSrc] = useState(root),
    [dst, setDst] = useState(""),
    [note, desc] = useState(""),
    [threshold, th] = useState("");
  const isRule = ["计算因子", "影响因素"].includes(type);
  return (
    <Dialog title="新建关系">
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault();
          mutate(
            "edges",
            {
              src,
              dst,
              label: type,
              note,
              threshold: isRule && threshold ? Number(threshold) : null,
            },
            "关系已创建",
          );
        }}
      >
        <Field label="关系类型" wide>
          <select
            value={type}
            onChange={(e) => {
              const t = e.target.value;
              change(t);
              setSrc(pair[t] && pair[t]![0] !== all[root].kind ? "" : root);
              setDst("");
            }}
          >
            {Object.keys(pair).map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </Field>
        <Field label="起点资产">
          <Picker
            asset={all[src]}
            kind={pair[type]?.[0]}
            exclude={[dst]}
            set={(k, a) => {
              add({ ...all, [k]: a });
              setSrc(k);
            }}
            placeholder="选择起点"
          />
        </Field>
        <Field label="终点资产">
          <Picker
            asset={all[dst]}
            kind={pair[type]?.[1]}
            exclude={[src]}
            set={(k, a) => {
              add({ ...all, [k]: a });
              setDst(k);
            }}
            placeholder="选择终点"
          />
        </Field>
        {isRule && (
          <Field
            label="起点指标变化率绝对值达到以下百分比时提示排查（可选）"
            wide
          >
            <input
              type="number"
              min="0"
              max="10000"
              step="any"
              value={threshold}
              onChange={(e) => th(e.target.value)}
              placeholder="例如 5 表示波动达到 5%"
            />
          </Field>
        )}
        <Field label={isRule ? "分析规则与排查建议" : "关系说明"} wide>
          <textarea
            rows={3}
            value={note}
            onChange={(e) => desc(e.target.value)}
          />
        </Field>
        <div className="foot">
          <button className="primary" disabled={!src || !dst}>
            确认创建
          </button>
        </div>
      </form>
    </Dialog>
  );
}
function Relation({
  e,
  after,
  all,
}: {
  e: Edge;
  after: () => void;
  all: Record<string, Asset>;
}) {
  const { admin, mutate } = useHub();
  const [confirm, ask] = useState(false);
  return (
    <Dialog title="关系详情">
      <div className="rel-diagram">
        <Name a={all[e.src]} />
        <ArrowRight size={20} />
        <Name a={all[e.dst]} />
      </div>
      <dl>
        <dt>关系类型</dt>
        <dd>{e.label}</dd>
        <dt>关系说明</dt>
        <dd>{e.note || "—"}</dd>
        {e.threshold != null && (
          <>
            <dt>触发规则</dt>
            <dd>起点指标变化率的绝对值 ≥ {e.threshold}%</dd>
          </>
        )}
      </dl>
      {admin && !e.auto && (
        <div className="foot">
          <button
            className="danger"
            onClick={async () => {
              if (!confirm) ask(true);
              else if (
                await mutate("edges/" + e.id, {}, "关系已移除", "DELETE")
              )
                after();
            }}
          >
            <Trash2 size={15} />
            {confirm ? "确认移除这条关系" : "移除关系"}
          </button>
        </div>
      )}
    </Dialog>
  );
}

type Point = { x: number; y: number };
type Position = Point & { w: number; h: number; side: string };
const labelOrder: Record<string, number> = {
  计算因子: 1,
  数据来源: 2,
  派生计算: 1,
  报表引用: 2,
  服务引用: 3,
};
function layout(
  root: string,
  edges: Edge[],
  all: Record<string, Asset>,
  width: number,
  height: number,
) {
  const adj = edges.filter((e) => e.src === root || e.dst === root);
  const other = (e: Edge) => (e.src === root ? e.dst : e.src);
  const vertical = adj
    .filter((e) => e.label === "分析维度")
    .reverse()
    .slice(0, 2);
  const left = adj.filter((e) => e.dst === root && !vertical.includes(e));
  const right = adj.filter((e) => e.src === root && !vertical.includes(e));
  const rank = (e: Edge) =>
    e.label === "数据来源"
      ? 0
      : all[other(e)].metric_type === "原子指标"
        ? 1
        : 2;
  left.sort((a, b) => rank(a) - rank(b) || other(a).localeCompare(other(b)));
  right.sort((a, b) => (labelOrder[a.label] || 4) - (labelOrder[b.label] || 4));
  const direct = new Set(adj.map(other));
  const firstEdge = new Map<string, Edge>();
  for (const e of edges)
    for (const key of [e.src, e.dst])
      if (!firstEdge.has(key)) firstEdge.set(key, e);
  const extra = Array.from(firstEdge.keys()).filter(
    (k) => k !== root && !direct.has(k),
  );
  const L = left.map(other),
    R = right.map(other);
  const leftKeys = new Set(L);
  for (const k of extra) {
    const first = firstEdge.get(k)!;
    (leftKeys.has(first.src) || leftKeys.has(first.dst) ? L : R).push(k);
  }
  const hasExtra = extra.length > 0;
  const w = Math.max(width, hasExtra ? 960 : 710),
    h = Math.max(height, 480, Math.max(L.length, R.length) * 106 + 70);
  const W = Math.max(147, Math.min(182, w * 0.202)),
    H = w > 825 ? 68 : 62;
  const result: Record<string, Position> = {};
  const place = (k: string, x: number, y: number, side: string) => {
    result[k] = {
      x: x - w / 2,
      y: y - h / 2,
      w: W + (k === root ? 14 : 0),
      h: H + (k === root ? 8 : 0),
      side,
    };
  };
  place(root, w / 2, h / 2, "root");
  vertical.forEach((v, i) =>
    place(
      other(v),
      w / 2,
      i === 0 ? h * 0.145 : h * 0.855,
      i === 0 ? "top" : "bottom",
    ),
  );
  [L, R].forEach((list, k) =>
    list.forEach((key, i) => {
      const y =
        list.length === 1
          ? 0.5
          : hasExtra
            ? 0.1 + (0.8 * i) / (list.length - 1)
            : 0.2 + (0.6 * i) / (list.length - 1);
      place(
        key,
        k
          ? w - W / 2 - w * (hasExtra ? 0.105 : 0.053)
          : W / 2 + w * (hasExtra ? 0.105 : 0.053),
        h * y,
        k ? "right" : "left",
      );
    }),
  );
  if (width > 0 && width < 575) {
    const inputs = [...L],
      outputs = [...R];
    vertical.forEach((v, i) => (i ? outputs : inputs).push(other(v)));
    const levels = Math.max(
      2,
      Math.ceil(Math.max(inputs.length, outputs.length) / 2),
    );
    const mw = Math.max(360, width),
      mh = Math.max(height, levels * 196 + 102);
    result[root] = { x: 0, y: 0, w: 152, h: 62, side: "root" };
    [inputs, outputs].forEach((list, j) =>
      list.forEach((k, i) => {
        result[k] = {
          x: (i % 2 === 0 ? -1 : 1) * (mw / 2 - 79),
          y: (j === 0 ? -1 : 1) * (109 + Math.floor(i / 2) * 98),
          w: 143,
          h: 54,
          side: "mobile",
        };
      }),
    );
    return {
      nodes: result,
      scale: Math.min(width / mw, height / mh, 1),
      w: mw,
      h: mh,
    };
  }
  const scale = Math.min(1, width / w, height / h);
  return { nodes: result, scale, w, h };
}
function Path({
  p,
  t,
  edge,
  active,
  click,
}: {
  p: Position;
  t: Position;
  edge: Edge;
  active: boolean;
  click: () => void;
}) {
  if (
    [p.side, t.side].includes("mobile") &&
    [p.side, t.side].includes("root")
  ) {
    const n = p.side === "mobile" ? p : t,
      sy = Math.sign(n.y),
      sx = Math.sign(n.x);
    const outer = Math.abs(n.y) > 140;
    const x1 = outer ? 0 : sx * 50,
      y1 = sy * 31,
      x2 = outer ? n.x - (sx * n.w) / 2 : n.x,
      y2 = outer ? n.y : n.y - sy * 27;
    const points = outer
      ? [
          [x1, y1],
          [x1, y2],
          [x2, y2],
        ]
      : [
          [x1, y1],
          [x1, sy * 54],
          [x2, sy * 54],
          [x2, y2],
        ];
    const path =
      "M " +
      (p.side === "mobile" ? points.reverse() : points)
        .map((x) => x.join(" "))
        .join(" L ");
    const cx = outer ? n.x : n.x,
      cy = outer ? n.y - sy * 42 : sy * 55;
    return (
      <g onClick={click} className="edge">
        <path
          d={path}
          className="edge-line"
          fill="none"
          markerEnd="url(#point)"
        />
        <rect
          x={cx - 27}
          y={cy - 10}
          rx="4"
          width="54"
          height="20"
          fill="#fafcff"
        />
        <text x={cx} y={cy} textAnchor="middle" dominantBaseline="middle">
          {edge.label}
        </text>
      </g>
    );
  }
  const dx = t.x - p.x,
    dy = t.y - p.y,
    sx = Math.sign(dx),
    sy = Math.sign(dy);
  const vert = Math.abs(dx) < 40;
  const bent = vert && p.side === t.side;
  if (bent && ["left", "right"].includes(p.side)) {
    const sign = p.side === "left" ? -1 : 1,
      dist = Math.abs(t.y - p.y);
    const lane = sign * Math.min(83, 22 + dist * 0.17);
    const a = p.x + (sign * p.w) / 2,
      b = t.x + (sign * t.w) / 2;
    const textX = (a + b) / 2 + lane * 0.8,
      textY = (p.y + t.y) / 2 + (dist > 300 ? 17 : 0);
    const path =
      "M " +
      a +
      " " +
      p.y +
      " C " +
      (a + lane) +
      " " +
      p.y +
      " " +
      (b + lane) +
      " " +
      t.y +
      " " +
      b +
      " " +
      t.y;
    return (
      <g onClick={click} className={"edge " + (active ? "active" : "")}>
        <path d={path} fill="none" stroke="transparent" strokeWidth="16" />
        <path
          d={path}
          className="edge-line"
          fill="none"
          markerEnd="url(#point)"
        />
        <rect
          x={textX - 27}
          y={textY - 10}
          rx="4"
          width="54"
          height="20"
          fill="#fafcff"
        />
        <text x={textX} y={textY} dominantBaseline="middle" textAnchor="middle">
          {edge.label}
        </text>
      </g>
    );
  }
  let x1 = p.x + (vert ? 0 : (sx * p.w) / 2),
    x2 = t.x - (vert ? 0 : (sx * t.w) / 2);
  let y1 = p.y + (vert ? (sy * p.h) / 2 : p.side === "root" ? sy * 15 : 0),
    y2 = t.y - (vert ? (sy * t.h) / 2 : t.side === "root" ? sy * 15 : 0);
  const cx = (x1 + x2) / 2,
    cy = (y1 + y2) / 2;
  const curve = bent ? (p.side === "left" ? 70 : -70) : 0;
  const d = vert
    ? "M " +
      x1 +
      " " +
      y1 +
      " C " +
      (x1 + curve) +
      " " +
      cy +
      " " +
      (x2 + curve) +
      " " +
      cy +
      " " +
      x2 +
      " " +
      y2
    : "M " +
      x1 +
      " " +
      y1 +
      " C " +
      (x1 + 0.54 * (x2 - x1)) +
      " " +
      y1 +
      " " +
      (x2 - 0.54 * (x2 - x1)) +
      " " +
      y2 +
      " " +
      x2 +
      " " +
      y2;
  const x = cx + (bent ? curve * 0.78 : 0),
    y = cy;
  return (
    <g onClick={click} className={"edge " + (active ? "active" : "")}>
      <path d={d} fill="none" stroke="transparent" strokeWidth="18" />
      <path
        d={d}
        className="edge-line"
        fill="none"
        markerEnd={"url(#" + (active ? "pointActive" : "point") + ")"}
      />
      <circle cx={x1} cy={y1} r="3" fill="white" strokeWidth="1.5" />
      <rect
        x={x - 30}
        y={y - 10}
        rx="5"
        width="60"
        height="20"
        fill="#fafcff"
      />
      <text x={x} y={y + 0.5} textAnchor="middle" dominantBaseline="middle">
        {edge.label}
      </text>
    </g>
  );
}
const types = Object.keys(kinds) as Kind[];
type GraphPage = {
  root: string;
  assets: Asset[];
  edges: Edge[];
  connectors: Edge[];
  more: boolean;
  size: number;
  offset: number;
};
function Inspector({ code }: { code: string }) {
  const hub = useHub();
  const { value, message } = useRead<Details>(
    "assets/" + encodeURIComponent(code),
  );
  if (!value) return message;
  const all = Object.fromEntries(value.sources.map((a) => [a.code, a]));
  return (
    <HubContext.Provider value={{ ...hub, all }}>
      <Info a={value.asset} />
    </HubContext.Provider>
  );
}
export default function Graph() {
  const { focus, go, admin, dialog, inspect, toast } = useHub();
  const [pageOffset, jump] = useState(0);
  const [query, apply] = useState("");
  const [filter, show] = useState(false),
    [hidden, hide] = useState<Kind[]>([]),
    [degree, depth] = useState(1);
  const params = new URLSearchParams({
    root: focus,
    q: query,
    hidden: hidden.join(","),
    depth: String(degree),
    offset: String(pageOffset),
    size: "10",
  });
  const { value: page, message } = useRead<GraphPage>("graph?" + params);
  const root = page?.root || "";
  const all = useMemo(
    () => Object.fromEntries((page?.assets || []).map((a) => [a.code, a])),
    [page],
  );
  const edges = useMemo(
    () => (page ? [...page.connectors, ...page.edges] : []),
    [page],
  );
  const [selection, select] = useState<string | undefined>(root),
    [panel, setPanel] = useState(true),
    [mode, view] = useState(false),
    [full, expand] = useState(false);
  const [zoom, setZoom] = useState(1),
    [offset, pan] = useState({ x: 0, y: 0 }),
    [pos, move] = useState<Record<string, Point>>({}),
    [hover, highlight] = useState("");
  const box = useRef<HTMLDivElement>(null),
    drag = useRef<{
      k: string;
      x: number;
      y: number;
      start: Point;
      didMove: boolean;
    } | null>(null);
  const [size, measure] = useState({ w: 820, h: 600 });
  const reset = () => {
    move({});
    pan({ x: 0, y: 0 });
    setZoom(1);
  };
  const focusNode = (k: string) => {
    jump(0);
    apply("");
    go("graph", k);
    select(k);
    setPanel(true);
    reset();
    view(false);
  };
  const inspectNode = (k: string) => {
    select(k);
    setPanel(true);
  };
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const obs = new ResizeObserver(([e]) =>
      measure({ w: e.contentRect.width, h: e.contentRect.height }),
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [mode, !!root]);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") expand(false);
    };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, []);
  useEffect(() => {
    if (root) {
      select(root);
      reset();
    }
  }, [root]);
  const base = useMemo(
    () => (root ? layout(root, edges, all, size.w, size.h) : undefined),
    [root, edges, all, size.w, size.h],
  );
  if (!page)
    return (
      <>
        <Head />
        <div className="card padded">
          {message}{" "}
          {focus && <button onClick={() => go("graph")}>返回默认图谱</button>}
        </div>
      </>
    );
  if (!root || !base)
    return (
      <>
        <Head />
        <div className="card">
          <Empty
            action={
              admin ? (
                <button onClick={() => go("sources")}>导入元数据</button>
              ) : null
            }
          >
            暂无可见资产
          </Empty>
        </div>
      </>
    );
  const a = all[selection || ""] || all[root];
  const nodes = { ...base.nodes };
  const ratio = base.scale * zoom;
  for (const [k, p] of Object.entries(pos))
    if (nodes[k]) nodes[k] = { ...nodes[k], ...p };
  const related = (e: Edge) =>
    dialog(<Relation e={e} all={all} after={() => focusNode(root)} />);
  const begin = (e: React.PointerEvent, k = "") => {
    if (e.button !== 0) return;
    if ((e.target as HTMLElement).closest(".edge")) return;
    e.stopPropagation();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    const start = k ? nodes[k] : offset;
    drag.current = {
      k,
      x: e.clientX,
      y: e.clientY,
      start: { x: start.x, y: start.y },
      didMove: false,
    };
  };
  function step(e: React.PointerEvent) {
    const d = drag.current;
    if (!d) return;
    const x = e.clientX - d.x,
      y = e.clientY - d.y;
    if (!d.didMove && Math.hypot(x, y) < 4) return;
    d.didMove = true;
    if (d.k)
      move((old) => ({
        ...old,
        [d.k]: { x: d.start.x + x / ratio, y: d.start.y + y / ratio },
      }));
    else pan({ x: d.start.x + x, y: d.start.y + y });
  }
  const currentKinds = types.filter((k) =>
    Object.keys(nodes).some((x) => all[x].kind === k),
  );
  return (
    <div className={"graph-page " + (full ? "fullscreen" : "")}>
      <Head>
        <button
          onClick={async () => {
            try {
              params.set("root", root);
              params.set("export", "true");
              download(
                "语义图谱-" + root + ".json",
                await api("graph?" + params),
              );
            } catch (e: any) {
              toast(e.message);
            }
          }}
        >
          <Download size={16} />
          导出图谱
        </button>
        {admin && (
          <button
            className="primary"
            onClick={() => dialog(<NewLink item={all[root]} />)}
          >
            <Plus size={18} />
            新建关系
          </button>
        )}
      </Head>
      <div className="graph-card card">
        <div className="graph-main">
          <div className="graph-bar">
            <Picker asset={all[root]} set={focusNode} />
            <div className="degree">
              <Layers size={16} />
              <select
                aria-label="关系深度"
                value={degree}
                onChange={(e) => {
                  jump(0);
                  depth(+e.target.value);
                  reset();
                }}
              >
                <option value="1">1 度关系</option>
                <option value="2">2 度关系</option>
              </select>
              <ChevronDown size={14} />
            </div>
            <div className="dropdown">
              <button
                className={"filter-button " + (hidden.length ? "accent" : "")}
                onClick={() => show(!filter)}
              >
                <SlidersHorizontal size={15} />
                筛选{hidden.length > 0 && " · " + hidden.length}
              </button>
              {filter && (
                <>
                  <div className="dismiss" onClick={() => show(false)} />
                  <div className="menu filters">
                    <h4>节点类型</h4>
                    {types.map((k) => (
                      <label key={k}>
                        <input
                          type="checkbox"
                          checked={!hidden.includes(k)}
                          onChange={() => {
                            jump(0);
                            hide(
                              hidden.includes(k)
                                ? hidden.filter((x) => x !== k)
                                : [...hidden, k],
                            );
                            select(root);
                            reset();
                          }}
                        />
                        {kinds[k].name}
                      </label>
                    ))}
                    <button
                      className="textlink"
                      onClick={() => {
                        jump(0);
                        hide([]);
                        reset();
                      }}
                    >
                      恢复全部
                    </button>
                  </div>
                </>
              )}
            </div>
            <div className="spacer" />
            <div className="seg">
              <button
                className={!mode ? "selected" : ""}
                title="图谱视图"
                onClick={() => view(false)}
              >
                <Network size={16} />
              </button>
              <button
                className={mode ? "selected" : ""}
                title="列表视图"
                onClick={() => view(true)}
              >
                <TableProperties size={16} />
              </button>
            </div>
            <button
              className="plain expand"
              title={full ? "退出全屏" : "全屏"}
              onClick={() => expand(!full)}
            >
              {full ? <Minimize2 size={17} /> : <Maximize2 size={17} />}
            </button>
          </div>
          {(query || page.more || pageOffset > 0) && (
            <div className="graph-pages">
              <form
                className="relation-search"
                onSubmit={(e) => {
                  e.preventDefault();
                  apply(
                    String(new FormData(e.currentTarget).get("q") || "").trim(),
                  );
                  jump(0);
                  reset();
                }}
              >
                <input
                  aria-label="搜索关联资产"
                  name="q"
                  maxLength={200}
                  placeholder="名称、编码、关系类型"
                  defaultValue={query}
                />
                <button type="submit">查找</button>
                {query && (
                  <button
                    type="button"
                    className="textlink"
                    onClick={() => {
                      jump(0);
                      apply("");
                      reset();
                    }}
                  >
                    清除
                  </button>
                )}
              </form>
              <small>
                {page.edges.length
                  ? pageOffset +
                    1 +
                    "–" +
                    (pageOffset + page.edges.length) +
                    " 条关系"
                  : "暂无匹配关系"}
                {page.connectors.length ? " · 已补全中心路径" : ""}
              </small>
              <Pager
                offset={pageOffset}
                size={page.size}
                more={page.more}
                change={(n) => {
                  jump(n);
                  select(root);
                  reset();
                }}
              />
            </div>
          )}
          {mode ? (
            <div className="overflow">
              <table>
                <thead>
                  <tr>
                    <th>起点资产</th>
                    <th>关系</th>
                    <th>终点资产</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {page.edges.map((e) => (
                    <tr key={e.id}>
                      <td>
                        <button
                          className="plain"
                          onClick={() => inspectNode(e.src)}
                        >
                          <Name a={all[e.src]} />
                        </button>
                      </td>
                      <td>{e.label}</td>
                      <td>
                        <button
                          className="plain"
                          onClick={() => inspectNode(e.dst)}
                        >
                          <Name a={all[e.dst]} />
                        </button>
                      </td>
                      <td>
                        <button className="textlink" onClick={() => related(e)}>
                          详情
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!edges.length && <Empty />}
            </div>
          ) : (
            <div className="surface">
              <div className="legend">
                {currentKinds.map((k) => (
                  <span key={k}>
                    <i style={{ background: kinds[k].color }} />
                    {kinds[k].name}
                  </span>
                ))}
              </div>
              <div
                ref={box}
                className="canvas"
                onPointerDown={(e) => begin(e)}
                onPointerMove={step}
                onPointerUp={() => {
                  const d = drag.current;
                  if (d?.k && !d.didMove) inspectNode(d.k);
                  drag.current = null;
                }}
                onPointerCancel={() => (drag.current = null)}
              >
                <div
                  className="world"
                  style={{
                    transform:
                      "translate(" +
                      offset.x +
                      "px," +
                      offset.y +
                      "px) scale(" +
                      ratio +
                      ")",
                  }}
                >
                  <svg
                    className="paths"
                    width="1"
                    height="1"
                    overflow="visible"
                  >
                    <defs>
                      {["point", "pointActive"].map((m, i) => (
                        <marker
                          id={m}
                          key={m}
                          viewBox="0 0 10 10"
                          refX="9"
                          refY="5"
                          markerWidth="7"
                          markerHeight="7"
                          orient="auto-start-reverse"
                        >
                          <path
                            d="M 0 1 L 10 5 L 0 9 z"
                            fill={i ? "#568af8" : "#a2b3cd"}
                          />
                        </marker>
                      ))}
                    </defs>
                    {edges.map((e) => (
                      <Path
                        key={e.id}
                        p={nodes[e.src]}
                        t={nodes[e.dst]}
                        edge={e}
                        active={e.src === hover || e.dst === hover}
                        click={() => related(e)}
                      />
                    ))}
                  </svg>
                  {Object.entries(nodes).map(([k, p]) => (
                    <button
                      key={k}
                      className={
                        "node " +
                        (k === root ? "center-node " : "") +
                        (k === a.code && panel ? "picked" : "")
                      }
                      title={all[k].name + " · 双击设为中心"}
                      style={{
                        left: p.x - p.w / 2,
                        top: p.y - p.h / 2,
                        width: p.w,
                        height: p.h,
                      }}
                      onPointerDown={(e) => begin(e, k)}
                      onMouseEnter={() => highlight(k)}
                      onMouseLeave={() => highlight("")}
                      onDoubleClick={() => focusNode(k)}
                      onClick={(e) => {
                        if (e.detail === 0) inspectNode(k);
                      }}
                    >
                      <Name a={all[k]} />
                    </button>
                  ))}
                </div>
              </div>
              <div className="map-footer">
                <div className="zoom">
                  <button
                    title="缩小"
                    onClick={() => setZoom(Math.max(0.4, zoom - 0.1))}
                  >
                    <Minus size={16} />
                  </button>
                  <button title="重置缩放" onClick={() => setZoom(1)}>
                    {Math.round(zoom * 100)}%
                  </button>
                  <button
                    title="放大"
                    onClick={() => setZoom(Math.min(2.5, zoom + 0.1))}
                  >
                    <Plus size={16} />
                  </button>
                  <i />
                  <button title="适应画布" onClick={reset}>
                    <Scan size={16} />
                  </button>
                </div>
                <span>
                  {Object.keys(nodes).length} 个节点
                  <span className="light-rule" /> {edges.length} 条关系
                </span>
              </div>
            </div>
          )}
        </div>
        {panel && (
          <aside className="inspector">
            <div className="panel-title">
              <h2>节点详情</h2>
              <button
                className="plain"
                aria-label="关闭节点详情"
                onClick={() => setPanel(false)}
              >
                <X size={18} />
              </button>
            </div>
            <div className="panel-content" key={a.code}>
              <Inspector code={a.code} />
            </div>
            <div className="panel-actions">
              <button onClick={() => inspect(a.code)}>
                查看详情
                <ArrowUpRight size={15} />
              </button>
              {a.code === root && a.kind === "metric" ? (
                <button className="primary" onClick={() => go("agent", a.code)}>
                  <Bot size={17} />
                  Agent 调试
                </button>
              ) : (
                <button className="primary" onClick={() => focusNode(a.code)}>
                  <Focus size={16} />
                  设为中心
                </button>
              )}
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}
