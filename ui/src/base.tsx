import {
  createContext,
  useContext,
  useState,
  useEffect,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import {
  ChartNoAxesColumn,
  Rocket,
  Table2,
  Boxes,
  BookOpen,
  FileChartColumn,
  Search,
  X,
  ChevronDown,
  Check,
  Copy,
  Database,
  Network,
  Layers3,
  ScanSearch,
  WandSparkles,
  ClipboardCheck,
  ShieldCheck,
  History,
  Bot,
  ChartSpline,
  ArrowRight,
  Inbox,
  FileCode2,
  LibraryBig,
  PanelsTopLeft,
} from "lucide-react";

export const kinds = {
  metric: {
    name: "指标",
    icon: ChartNoAxesColumn,
    color: "#3474fa",
    bg: "#e9f1ff",
  },
  dimension: { name: "维度", icon: Boxes, color: "#8958ea", bg: "#f2ebff" },
  table: { name: "数据表", icon: Table2, color: "#12ac92", bg: "#e0f7f1" },
  report: {
    name: "报表",
    icon: FileChartColumn,
    color: "#f19827",
    bg: "#fff3df",
  },
  service: {
    name: "数据服务",
    icon: FileCode2,
    color: "#06a8c9",
    bg: "#e2f7fc",
  },
  dataset: {
    name: "BI 数据集",
    icon: PanelsTopLeft,
    color: "#207abf",
    bg: "#e4f4ff",
  },
  topic: {
    name: "业务主题",
    icon: LibraryBig,
    color: "#9c59cf",
    bg: "#f4e9ff",
  },
  term: { name: "业务术语", icon: BookOpen, color: "#de5a83", bg: "#ffedf3" },
};
export const sections = [
  {
    group: "资产管理",
    items: [
      ["catalog", "资产目录", Layers3],
      ["metrics", "指标管理", ChartNoAxesColumn],
      ["terms", "业务术语", BookOpen],
      ["graph", "语义图谱", Network],
    ],
  },
  {
    group: "数据集成",
    items: [
      ["init", "全量初始化", WandSparkles],
      ["sources", "数据源管理", Database],
      ["extract", "逆向解析", ScanSearch],
    ],
  },
  {
    group: "智能应用",
    items: [
      ["agent", "Agent 调试", Bot],
      ["analysis", "归因分析", ChartSpline],
    ],
  },
  {
    group: "平台治理",
    items: [
      ["review", "审核中心", ClipboardCheck],
      ["releases", "发布中心", Rocket],
      ["roles", "权限管理", ShieldCheck],
      ["audit", "操作日志", History],
    ],
  },
] as const;
export type Page = (typeof sections)[number]["items"][number][0];
export type Kind = keyof typeof kinds;
export type Asset = {
  code: string;
  kind: Kind;
  name: string;
  domain: string;
  description: string;
  origin: string;
  owner: string;
  level: number;
  aliases: string[];
  formula?: string;
  unit?: string;
  grain?: string;
  time_field?: string;
  dimensions?: string[];
  sources?: string[];
  engine?: string;
  columns?: { name: string; type: string; comment: string }[];
  version: number;
  updated: string;
  stale?: boolean;
  managed_by?: string;
  filters?: string;
  metric_type?: string;
  evidence?: string;
  register_usage?: boolean;
  provenance?: {
    container: string;
    dataset: string;
    dialect: string;
    frequency: number;
    template_id: string;
    masked: boolean;
  };
  dimension_columns?: Record<string, string>;
  warnings?: string[];
};
export type Edge = {
  id: string;
  src: string;
  dst: string;
  label: string;
  note?: string;
  threshold?: number;
  auto?: boolean;
};
export type Role = {
  id: string;
  name: string;
  domains: string[];
  level: number;
};
export type Proposal = {
  id: string;
  asset: Asset;
  author: string;
  created: string;
  status: string;
  note?: string;
  reviewer?: string;
};
export type Data = {
  user: string;
  role: Role;
  demo: boolean;
  downloadable: boolean;
  assets: Asset[];
  edges: Edge[];
  roles: Role[];
  events: { at: string; actor: string; action: string; target: string }[];
  proposals: Proposal[];
};
export type Hub = {
  data: Data;
  all: Record<string, Asset>;
  admin: boolean;
  editor: boolean;
  page: Page;
  focus: string;
  go: (p: Page, k?: string) => void;
  inspect: (k: string) => void;
  edit: (a?: Partial<Asset>) => void;
  toast: (m: string) => void;
  close: () => void;
  dialog: (v: ReactNode) => void;
  reload: () => Promise<void>;
  mutate: (
    path: string,
    body: any,
    success: string,
    method?: string,
  ) => Promise<boolean>;
};
export const HubContext = createContext<Hub>(null!);
export const useHub = () => useContext(HubContext);
export function time(t: string, full = true) {
  return t
    ? new Date(t)
        .toLocaleString("sv-SE", { timeZone: "Asia/Shanghai" })
        .slice(0, full ? 16 : 10)
    : "—";
}
export function split(s: string) {
  return s
    .split(/[,，、\n]/)
    .map((x) => x.trim())
    .filter(Boolean);
}
export function download(name: string, data: unknown) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
  );
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
export async function api(
  path: string,
  body?: any,
  method = body ? "POST" : "GET",
) {
  const r = await fetch("/api/" + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const b = await r.json().catch(() => ({ detail: "服务暂时不可用" }));
  if (!r.ok)
    throw Object.assign(new Error(b.detail || "请求失败"), {
      status: r.status,
    });
  return b;
}
export function SymbolBox({ kind }: { kind: Kind }) {
  const k = kinds[kind];
  return (
    <span
      className={"symbol " + kind}
      style={{ color: k.color, background: k.bg }}
    >
      <k.icon size={20} strokeWidth={kind === "metric" ? 2.8 : 1.9} />
    </span>
  );
}
export function Name({ a }: { a: Asset }) {
  return (
    <span className="asset-name">
      <SymbolBox kind={a.kind} />
      <span>
        <b>{a.name}</b>
        <small>{a.code}</small>
      </span>
    </span>
  );
}
export function Avatar({ name }: { name: string }) {
  return (
    <span className={"avatar a" + (name.charCodeAt(0) % 4)}>{name[0]}</span>
  );
}
export function State({ a }: { a: Asset }) {
  return (
    <span className={"pill " + (a.stale ? "warn" : "ok")}>
      <i />
      {a.stale ? "待复核" : "已发布"}
    </span>
  );
}
export function Empty({
  children,
  action,
}: {
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <Inbox size={32} strokeWidth={1.4} />
      {children || "暂无匹配的记录"}
      {action}
    </div>
  );
}
export function Head({
  title,
  children,
}: {
  title?: ReactNode;
  children?: ReactNode;
}) {
  const { page } = useHub();
  return (
    <div className="page-title">
      <h1>
        {title ||
          sections.flatMap((x) => [...x.items]).find((x) => x[0] === page)?.[1]}
      </h1>
      <div className="actions">{children}</div>
    </div>
  );
}
export function Field({
  label,
  children,
  wide = false,
}: {
  label: string;
  children: ReactNode;
  wide?: boolean;
}) {
  return (
    <label className={wide ? "wide" : ""}>
      <span>{label}</span>
      {children}
    </label>
  );
}
export function SearchBox({
  value,
  set,
  placeholder = "搜索名称、编码或同义词",
  auto = false,
}: {
  value: string;
  set: (s: string) => void;
  placeholder?: string;
  auto?: boolean;
}) {
  return (
    <div className="searchbox">
      <Search size={16} />
      <input
        autoFocus={auto}
        placeholder={placeholder}
        value={value}
        onChange={(e) => set(e.target.value)}
      />
      {value && (
        <button type="button" className="plain" onClick={() => set("")}>
          <X size={15} />
        </button>
      )}
    </div>
  );
}
export function match(a: Asset, q: string) {
  return [a.name, a.code, ...a.aliases]
    .join(" ")
    .toLowerCase()
    .includes(q.trim().toLowerCase());
}
export function Dialog({
  title,
  children,
  wide = false,
  close,
}: {
  title: string;
  children: ReactNode;
  wide?: boolean;
  close?: () => void;
}) {
  const hub = useHub();
  const end = close || hub.close;
  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      if (e.key === "Escape") end();
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [end]);
  return createPortal(
    <div
      className="overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) end();
      }}
    >
      <div
        className={"dialog " + (wide ? "large" : "")}
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <div className="dialog-top">
          <h2>{title}</h2>
          <button className="plain" aria-label="关闭" onClick={end}>
            <X size={19} />
          </button>
        </div>
        <div className="dialog-body">{children}</div>
      </div>
    </div>,
    document.body,
  );
}
export function Code({ text }: { text: string }) {
  const { toast } = useHub();
  return (
    <div className="code">
      <pre>
        {text
          .split(
            /\b(SUM|COUNT|AVG|MIN|MAX|DISTINCT|WHERE|NULLIF|SELECT|FROM|AND|AS)\b/g,
          )
          .map((w, i) => (i % 2 ? <strong key={i}>{w}</strong> : w))}
      </pre>
      <button
        className="plain"
        type="button"
        title="复制"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(text);
            toast("已复制");
          } catch {
            toast("浏览器限制了剪贴板，请手动复制");
          }
        }}
      >
        <Copy size={14} />
      </button>
    </div>
  );
}
export function Picker({
  asset,
  set,
  list,
  placeholder = "定位资产",
}: {
  asset?: Asset;
  set: (s: string) => void;
  list: Asset[];
  placeholder?: string;
}) {
  const [open, show] = useState(false),
    [q, search] = useState("");
  return (
    <div className="picker dropdown">
      <button type="button" className="pick-button" onClick={() => show(!open)}>
        {asset ? (
          <>
            <SymbolBox kind={asset.kind} />
            <span>{asset.name}</span>
          </>
        ) : (
          placeholder
        )}
        <ChevronDown size={15} />
      </button>
      {open && (
        <>
          <div className="dismiss" onClick={() => show(false)} />
          <div className="menu">
            <SearchBox value={q} set={search} auto />
            <div>
              {list
                .filter((a) => match(a, q))
                .map((a) => (
                  <button
                    type="button"
                    key={a.code}
                    onClick={() => {
                      set(a.code);
                      show(false);
                      search("");
                    }}
                  >
                    <Name a={a} />
                    {a.code === asset?.code && <Check size={16} />}
                  </button>
                ))}
              {!list.some((a) => match(a, q)) && <Empty />}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
export function NavTo({ k }: { k: string }) {
  const { all, inspect } = useHub();
  return all[k] ? (
    <button type="button" className="textlink" onClick={() => inspect(k)}>
      {all[k].name}
      <ArrowRight size={14} />
    </button>
  ) : (
    <>{k}</>
  );
}
