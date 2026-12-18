/// <reference types="vite/client" />
import fineForm from "../../examples/finereport.frm?raw";
import { FormEvidence, type FormReport } from "./FormEvidence";
import fineReport from "../../examples/finereport.cpt?raw";
import fineBI from "../../examples/finebi.json?raw";
import smartReport from "../../examples/smartbi.json?raw";
import smartTopic from "../../examples/smartbi-topic.json?raw";
import historySample from "../../examples/sql-history.csv?raw";
import pythonSample from "../../examples/service.py?raw";
import { useEffect, useState } from "react";
import {
  Plus,
  FileChartColumn,
  PanelsTopLeft,
  LibraryBig,
  FileCode2,
  ChartNoAxesColumn,
  RotateCcw,
  Network,
  ScanSearch,
  ArrowRight,
  Pencil,
  History,
  Check,
  Upload,
  ChevronRight,
  Database,
  Download,
} from "lucide-react";
import {
  Asset,
  useHub,
  kinds,
  Kind,
  Head,
  Empty,
  Avatar,
  Picker,
  Name,
  time,
  Code,
  State,
  Field,
  Dialog,
  download,
  api,
  Proposal,
  Role,
  match,
  SearchBox,
  useRead,
  Pager,
  type PageResult,
  type Details,
  HubContext,
  split,
} from "./base";
import { Info } from "./graph";

export function Detail({ code }: { code: string }) {
  const hub = useHub();
  const { value, message } = useRead<Details>(
    "assets/" + encodeURIComponent(code),
  );
  if (!value) return <Dialog title="资产详情">{message}</Dialog>;
  const all = Object.fromEntries(
    [value.asset, ...value.sources].map((a) => [a.code, a]),
  );
  return (
    <HubContext.Provider value={{ ...hub, all }}>
      <AssetDetail a={value.asset} />
    </HubContext.Provider>
  );
}
function AssetDetail({ a }: { a: Asset }) {
  const { admin, editor, go, edit, toast } = useHub();
  const code = a.code;
  const [items, set] = useState<Asset[]>([]);
  const [version, select] = useState(0);
  useEffect(() => {
    select(0);
    set([]);
    if (admin)
      api("history/" + encodeURIComponent(code))
        .then(set)
        .catch((e) => toast(e.message));
  }, [code, admin]);
  if (!a) return null;
  return (
    <Dialog title="资产详情">
      {items.length > 1 && (
        <div className="version">
          <History size={16} />
          版本记录
          <select
            value={version || a.version}
            onChange={(e) => select(+e.target.value)}
          >
            {items.map((i) => (
              <option key={i.version} value={i.version}>
                v{i.version} · {time(i.updated)}{" "}
                {i.version === a.version ? "当前版本" : ""}
              </option>
            ))}
          </select>
        </div>
      )}
      {a.stale && (
        <p className="notice warning">
          上游定义已变化。请复核口径并重新提交，复核完成前 Agent
          不会使用此指标。
        </p>
      )}
      <Info a={items.find((i) => i.version === version) || a} full />
      <div className="foot">
        <button onClick={() => go("graph", a.code)}>
          <Network size={16} />
          在图谱中查看
        </button>
        {a.managed_by && <small>由初始化批次「{a.managed_by}」维护</small>}
        {editor && !a.managed_by && a.kind !== "table" && (
          <button className="primary" onClick={() => edit(a)}>
            <Pencil size={15} />
            编辑口径
          </button>
        )}
      </div>
    </Dialog>
  );
}
export function Editor({ seed = {} }: { seed?: Partial<Asset> }) {
  const { data, all, mutate, go, toast } = useHub();
  const [chosen, selectSource] = useState<Record<string, Asset>>({});
  const existing = !!seed.version;
  const [kind, pick] = useState<Kind>(seed.kind || "metric"),
    [sources, source] = useState<string[]>(seed.sources || []);
  const [busy, work] = useState(false);
  const metric = kind === "metric";
  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (metric && !sources.length) return toast("请绑定至少一个来源");
    const f = new FormData(e.currentTarget);
    const obj = {
      ...Object.fromEntries(f),
      kind,
      level: Number(f.get("level")),
      version: seed.version || 0,
      aliases: split(String(f.get("aliases"))),
      dimensions: metric ? split(String(f.get("dimensions"))) : [],
      sources: metric ? sources : [],
      register_usage: f.get("register_usage") === "on",
      origin: seed.origin || "正向定义",
      evidence: seed.evidence || "",
      provenance: seed.provenance,
      dimension_columns: Object.fromEntries(
        Object.keys(seed.dimension_columns || {})
          .filter(
            (d) =>
              split(String(f.get("dimensions"))).includes(d) &&
              String(f.get("map." + d) || "").trim(),
          )
          .map((d) => [d, String(f.get("map." + d)).trim()]),
      ),
    };
    for (const key of Object.keys(seed.dimension_columns || {}))
      delete (obj as Record<string, unknown>)["map." + key];
    work(true);
    if (await mutate("proposals", obj, "已提交审核")) go("review");
    work(false);
  };
  return (
    <Dialog title={(existing ? "编辑" : "新建") + kinds[kind].name} wide>
      <form onSubmit={submit} className="form">
        {!!seed.warnings?.length && (
          <p className="notice warning wide">{seed.warnings.join("；")}</p>
        )}
        <Field label="资产类型">
          <select
            value={kind}
            onChange={(e) => pick(e.target.value as Kind)}
            disabled={existing || !!seed.origin}
          >
            {(Object.keys(kinds) as Kind[])
              .filter((k) => k !== "table")
              .map((k) => (
                <option value={k} key={k}>
                  {kinds[k].name}
                </option>
              ))}
          </select>
        </Field>
        {metric ? (
          <Field label="指标类型">
            <select name="metric_type" defaultValue={seed.metric_type}>
              {["原子指标", "派生指标", "复合指标"].map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
          </Field>
        ) : (
          <div />
        )}
        <Field label="中文名称 *">
          <input
            name="name"
            defaultValue={seed.name}
            placeholder="例如 支付金额"
            required
            maxLength={60}
          />
        </Field>
        <Field label="唯一编码 *">
          <input
            name="code"
            defaultValue={seed.code}
            placeholder="例如 pay_amount"
            readOnly={existing}
            pattern="[a-zA-Z_][a-zA-Z_0-9.]*"
            required
          />
        </Field>
        <Field label="业务域 *">
          <input
            name="domain"
            defaultValue={seed.domain || data.domains[0] || ""}
            list="domains"
            required
            placeholder="选择或输入业务域"
          />
          <datalist id="domains">
            {data.domains.map((d) => (
              <option key={d}>{d}</option>
            ))}
          </datalist>
        </Field>
        <Field label="负责人 *">
          <input name="owner" defaultValue={seed.owner || data.user} required />
        </Field>
        <Field label="业务定义 *" wide>
          <textarea
            name="description"
            rows={3}
            defaultValue={seed.description}
            required
            placeholder="统计范围、时间口径、业务含义与排除项"
          />
        </Field>
        <Field label="同义词">
          <input
            name="aliases"
            defaultValue={seed.aliases?.join("，")}
            placeholder="多个别名用逗号分隔"
          />
        </Field>
        <Field label="安全等级">
          <select name="level" defaultValue={seed.level || 1}>
            {["L1 · 内部", "L2 · 敏感", "L3 · 机密"]
              .slice(0, data.role.level)
              .map((v, i) => (
                <option key={i} value={i + 1}>
                  {v}
                </option>
              ))}
          </select>
        </Field>
        {metric && (
          <>
            <Field label="分析粒度 *">
              <input
                name="grain"
                defaultValue={seed.grain}
                placeholder="如 日、月"
                required
              />
            </Field>
            <Field label="计量单位 *">
              <input
                name="unit"
                defaultValue={seed.unit}
                required
                placeholder="如 元、笔"
              />
            </Field>
            <Field label="时间字段" wide>
              <input
                name="time_field"
                defaultValue={seed.time_field}
                placeholder="如 pay_time，须与来源字段一致"
              />
            </Field>
            <Field label="依赖来源 *" wide>
              <div className="tags">
                {sources.map((k) => (
                  <button
                    type="button"
                    className="tag"
                    key={k}
                    onClick={() => source(sources.filter((x) => x !== k))}
                  >
                    {chosen[k]?.name || all[k]?.name || k} ×
                  </button>
                ))}
              </div>
              <Picker
                placeholder="添加来源表或上游指标"
                set={(k, a) => {
                  selectSource({ ...chosen, [k]: a });
                  source([...sources, k]);
                }}
                kind="table,metric"
                exclude={[...sources, ...(seed.code ? [seed.code] : [])]}
                active
              />
            </Field>
            <Field label="计算表达式 *" wide>
              <textarea
                rows={2}
                className="mono"
                name="formula"
                defaultValue={seed.formula}
                required
                placeholder="SUM(pay_amount)"
              />
            </Field>
            <Field label="筛选条件">
              <input
                name="filters"
                defaultValue={seed.filters}
                placeholder="如 pay_status = 'SUCCESS'"
              />
            </Field>
            <Field label="分析维度">
              <input
                name="dimensions"
                defaultValue={seed.dimensions?.join("，")}
                placeholder="多个维度用逗号分隔"
              />
            </Field>
          </>
        )}
        {Object.entries(seed.dimension_columns || {}).map(([key, col]) => (
          <Field key={key} label={key + " · 维度列"}>
            <input name={"map." + key} defaultValue={col} />
          </Field>
        ))}
        {seed.evidence && !seed.origin?.startsWith("SQL日志 · ") && (
          <label className="wide check">
            <input
              type="checkbox"
              name="register_usage"
              defaultChecked={seed.register_usage}
            />
            审核通过时登记来源资产，并添加图谱引用关系
          </label>
        )}
        {seed.evidence && (
          <div className="wide">
            <h4>依据 · {seed.origin}</h4>
            <Code text={seed.evidence} />
          </div>
        )}
        <div className="foot">
          <button className="primary" disabled={busy}>
            提交审核 <ArrowRight size={16} />
          </button>
        </div>
      </form>
    </Dialog>
  );
}
export function Catalog() {
  const { data, editor, page, edit, inspect, go } = useHub();
  const [q, set] = useState(""),
    [domain, filter] = useState(""),
    [kind, type] = useState("");
  const fixed =
    page === "metrics" ? "metric" : page === "terms" ? "term" : null;
  const [offset, jump] = useState(0);
  const size = 20;
  const { value, message } = useRead<PageResult>(
    "catalog?" +
      new URLSearchParams({
        q,
        domain,
        kind: fixed || kind,
        offset: String(offset),
        size: String(size),
      }),
    q ? 130 : 0,
  );
  const rows = value?.items || [];
  useEffect(() => {
    if (value && offset >= value.total && offset > 0) jump(0);
  }, [value, offset]);
  return (
    <>
      <Head>
        {editor && (
          <>
            {fixed === "metric" && (
              <button onClick={() => go("extract")}>
                <ScanSearch size={16} />
                逆向解析
              </button>
            )}
            <button
              className="primary"
              onClick={() => edit({ kind: fixed || "metric" })}
            >
              <Plus size={17} />
              新建{fixed ? kinds[fixed].name : "资产"}
            </button>
          </>
        )}
      </Head>
      <div className="card">
        <div className="tools">
          <SearchBox
            value={q}
            set={(v) => {
              set(v);
              jump(0);
            }}
          />
          {!fixed && (
            <select
              value={kind}
              onChange={(e) => {
                type(e.target.value);
                jump(0);
              }}
            >
              <option value="">全部类型</option>
              {Object.entries(kinds).map(([k, v]) => (
                <option key={k} value={k}>
                  {v.name}
                </option>
              ))}
            </select>
          )}
          <select
            value={domain}
            onChange={(e) => {
              filter(e.target.value);
              jump(0);
            }}
          >
            <option value="">全部业务域</option>
            {(value?.domains || data.domains).map((d) => (
              <option key={d}>{d}</option>
            ))}
          </select>
          <small className="right">
            {value ? "共 " + value.total + " 项资产" : ""}
          </small>
          <Pager
            offset={offset}
            size={size}
            total={value?.total}
            change={jump}
          />
        </div>
        <div className="overflow">
          <table>
            <thead>
              <tr>
                {[
                  "资产名称",
                  "类型",
                  "业务域",
                  "负责人",
                  "状态",
                  "更新日期",
                  "操作",
                ].map((k) => (
                  <th key={k}>{k}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.code} onClick={() => inspect(a.code)}>
                  <td>
                    <Name a={a} />
                  </td>
                  <td>
                    {a.kind === "metric" ? a.metric_type : kinds[a.kind].name}
                  </td>
                  <td>{a.domain}</td>
                  <td>
                    <Avatar name={a.owner} />
                    {a.owner}
                  </td>
                  <td>
                    <State a={a} />
                  </td>
                  <td>{time(a.updated, false)}</td>
                  <td>
                    <button
                      className="textlink"
                      onClick={(e) => {
                        e.stopPropagation();
                        go("graph", a.code);
                      }}
                    >
                      查看图谱
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!value ? message : !rows.length && <Empty />}
        </div>
        {value && value.total > size && (
          <div className="browse-foot">
            <small>
              显示 {offset + 1}–{offset + rows.length} 项
            </small>
            <Pager
              offset={offset}
              size={size}
              total={value.total}
              change={(next) => {
                jump(next);
                document.querySelector("main")?.scrollTo(0, 0);
              }}
            />
          </div>
        )}
      </div>
    </>
  );
}
export function ReviewPanel({ p }: { p: Proposal }) {
  const { admin, edit, mutate, data } = useHub();
  const [note, set] = useState("");
  const act = (action: string) =>
    mutate(
      "review/" + p.id,
      { action, note },
      action === "approve" ? "审核通过，资产已发布" : "已退回申请",
    );
  const a = p.asset;
  const { value: current } = useRead<Details>(
    a.version ? "assets/" + encodeURIComponent(a.code) : "",
  );
  const prev = current?.asset;
  return (
    <Dialog title="审核申请" wide>
      <p className="notice">
        {p.author} 于 {time(p.created)} 提交 · {a.origin}
      </p>
      {prev && a.version > 0 && (
        <details>
          <summary>查看当前线上版本 v{prev.version}</summary>
          <Info a={prev} full />
        </details>
      )}
      {a.register_usage && (
        <p className="notice">
          通过后将一并登记来源资产「{a.origin}」及其引用关系。
        </p>
      )}
      <Info a={a} full />
      {p.status === "pending" && admin && (
        <>
          <Field label="审核意见">
            <textarea
              value={note}
              rows={2}
              onChange={(e) => set(e.target.value)}
              placeholder="退回时请填写修改建议"
            />
          </Field>
          <div className="foot">
            <button className="danger" onClick={() => act("reject")}>
              退回
            </button>
            <button
              className="primary"
              onClick={() => act("approve")}
              disabled={!data.demo && p.author === data.user}
            >
              <Check size={16} />
              通过并发布
            </button>
          </div>
        </>
      )}
      {p.status !== "pending" && (
        <div className="notice">
          审核人 {p.reviewer} · {p.note || "已通过"}
        </div>
      )}
      {p.status === "rejected" && (
        <div className="foot">
          <button className="primary" onClick={() => edit(a)}>
            修改并重新提交
          </button>
        </div>
      )}
    </Dialog>
  );
}
export function ReviewList() {
  const { data, dialog } = useHub();
  const [tab, set] = useState("pending");
  const labels = { pending: "待审核", published: "已发布", rejected: "已退回" };
  const rows = data.proposals.filter((p) => p.status === tab);
  return (
    <>
      <Head />
      <div className="card">
        <div className="tabs">
          {Object.entries(labels).map(([k, n]) => (
            <button
              key={k}
              className={tab === k ? "active" : ""}
              onClick={() => set(k)}
            >
              {n} {data.proposals.filter((p) => p.status === k).length}
            </button>
          ))}
        </div>
        <div className="overflow">
          <table>
            <thead>
              <tr>
                <th>审核资产</th>
                <th>来源</th>
                <th>业务域</th>
                <th>申请人</th>
                <th>提交时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.id} onClick={() => dialog(<ReviewPanel p={p} />)}>
                  <td>
                    <Name a={p.asset} />
                  </td>
                  <td>{p.asset.origin}</td>
                  <td>{p.asset.domain}</td>
                  <td>{p.author}</td>
                  <td>{time(p.created)}</td>
                  <td>
                    <button className="textlink">查看申请</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!rows.length && <Empty />}
        </div>
      </div>
    </>
  );
}

function EditRole({ role }: { role: Role }) {
  const { data, mutate } = useHub();
  const [domains, set] = useState(role.domains),
    [level, lvl] = useState(role.level);
  return (
    <Dialog title={"调整权限 · " + role.name}>
      <Field label="最高可见等级">
        <select value={level} onChange={(e) => lvl(+e.target.value)}>
          <option value="1">L1 · 内部</option>
          <option value="2">L2 · 敏感</option>
          <option value="3">L3 · 机密</option>
        </select>
      </Field>
      <h4>业务域</h4>
      {["*", ...data.domains].map((d) => (
        <label key={d} className="check">
          <input
            type="checkbox"
            checked={domains.includes(d)}
            disabled={d !== "*" && domains.includes("*")}
            onChange={(e) =>
              set(
                e.target.checked
                  ? d === "*"
                    ? ["*"]
                    : [...domains, d]
                  : domains.filter((x) => x !== d),
              )
            }
          />
          {d === "*" ? "全部业务域（含未来新增）" : d}
        </label>
      ))}
      <p className="hint">取消所有勾选后，该角色将无法访问任何资产。</p>
      <div className="foot">
        <button
          className="primary"
          onClick={() =>
            mutate("roles/" + role.id, { domains, level }, "权限已更新", "PUT")
          }
        >
          保存授权
        </button>
      </div>
    </Dialog>
  );
}
export function Admin() {
  const { data, dialog, page, reload } = useHub();
  const rights: Record<string, string> = {
    admin: "全部操作、发布与授权",
    editor: "浏览、逆向解析与提交",
    viewer: "浏览、检索与分析",
    agent: "上下文与归因 API",
  };
  return (
    <>
      <Head>
        <button onClick={reload}>刷新</button>
      </Head>
      <div className="card overflow">
        {page === "roles" ? (
          <>
            <p className="notice">
              权限按角色、业务域和安全等级共同生效。缺少任一依赖来源的访问权限时，对应指标也不可见。
            </p>
            <table>
              <thead>
                <tr>
                  <th>角色</th>
                  <th>操作范围</th>
                  <th>业务域</th>
                  <th>安全上限</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {[...data.roles].reverse().map((r) => (
                  <tr key={r.id}>
                    <td>
                      <b>{r.name}</b>
                    </td>
                    <td>{rights[r.id]}</td>
                    <td>
                      {r.domains.includes("*")
                        ? "全部业务域"
                        : r.domains.join("、") || "无"}
                    </td>
                    <td>L{r.level}</td>
                    <td>
                      {r.id !== "admin" ? (
                        <button
                          className="textlink"
                          onClick={() => dialog(<EditRole role={r} />)}
                        >
                          调整权限
                        </button>
                      ) : (
                        "系统内置"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        ) : (
          <>
            <div className="tools">最近 200 条操作记录</div>
            <table>
              <thead>
                <tr>
                  <th>操作时间（北京时间）</th>
                  <th>执行人</th>
                  <th>操作</th>
                  <th>对象</th>
                </tr>
              </thead>
              <tbody>
                {data.events.map((e, i) => (
                  <tr key={i}>
                    <td>{time(e.at)}</td>
                    <td>{e.actor}</td>
                    <td>{e.action}</td>
                    <td>{e.target}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!data.events.length && <Empty />}
          </>
        )}
      </div>
    </>
  );
}

const formats = [
  {
    value: "FineReport",
    title: "FineReport",
    sub: "帆软报表",
    icon: FileChartColumn,
    example: fineReport,
    label: "渠道交易日报",
    hint: "上传明文 CPT、FRM 或 XML，FRM 可提取隐藏页签、图表与报表块的字段绑定。",
  },
  {
    value: "FineBI",
    title: "FineBI",
    sub: "帆软数据集",
    icon: PanelsTopLeft,
    example: fineBI,
    label: "经营驾驶舱",
    hint: "按示例整理数据集 JSON，可包含字段聚合、计算表达式、维度和筛选条件。",
  },
  {
    value: "SmartBI",
    title: "SmartBI",
    sub: "报表数据集",
    icon: ChartNoAxesColumn,
    example: smartReport,
    label: "渠道经营日报",
    hint: "导入报表数据集 SQL、明文 XML 或带有字段说明的 JSON。",
  },
  {
    value: "SmartBI业务主题",
    title: "业务主题",
    sub: "SmartBI",
    icon: LibraryBig,
    example: smartTopic,
    label: "交易分析空间",
    hint: "按示例导入 SmartBI 业务主题 JSON。审核后可登记主题并关联度量，保留维度列映射。",
  },
  {
    value: "SQL日志",
    title: "SQL 日志",
    sub: "历史查询",
    icon: History,
    example: historySample,
    label: "交易域历史查询",
    hint: "上传已脱敏的 CSV、TSV、JSON、JSONL 或纯 SQL。合并查询模板并隐藏常量，保留表名、字段名和别名。",
  },
  {
    value: "Python",
    title: "Python",
    sub: "数据服务",
    icon: FileCode2,
    example: pythonSample,
    label: "区域支付查询",
    hint: "仅解析 Python 中的静态 SQL 字符串，动态拼接部分请先展开。",
  },
  {
    value: "SQL",
    title: "SQL",
    sub: "静态查询",
    icon: Database,
    example:
      "SELECT channel, SUM(pay_amount) AS channel_gmv\nFROM dwd.payment\nWHERE pay_status = 'SUCCESS'\nGROUP BY channel",
    label: "渠道支付查询",
    hint: "粘贴或上传 SQL。包含联表、窗口函数或子查询时，请复核聚合范围。",
  },
];
function LocalFile({
  set,
  history = false,
  disabled = false,
}: {
  set: (t: string, file: string) => void;
  history?: boolean;
  disabled?: boolean;
}) {
  const { toast } = useHub();
  return (
    <label className="file">
      <Upload size={15} />
      上传文件
      <input
        type="file"
        disabled={disabled}
        accept={
          history
            ? ".csv,.tsv,.json,.jsonl,.ndjson,.sql,.txt,.log"
            : ".sql,.py,.json,.xml,.cpt,.frm,.txt"
        }
        onChange={async (e) => {
          const input = e.currentTarget,
            f = input.files?.[0];
          if (!f) return;
          input.value = "";
          if (f.size > 8000000) return toast("文件不能超过 8 MB");
          const t = await f.text();
          if (t.includes("\u0000") || t.includes("\ufffd"))
            return toast("请先转换为 UTF-8 明文，再导入分析");
          set(t, f.name);
        }}
      />
    </label>
  );
}

type ParseResult = {
  form?: FormReport;
  candidates: Asset[];
  skipped: number;
  reasons: Record<string, number>;
  stats: {
    total: number;
    accepted: number;
    unique: number;
    duplicates: number;
    metrics: number;
    truncated: number;
  };
};
export function Reverse() {
  const { toast, edit } = useHub();
  const [i, type] = useState(0),
    [source, set] = useState(""),
    [name, title] = useState(""),
    [res, result] = useState<ParseResult>(),
    [loading, start] = useState(false),
    [dialect, setDialect] = useState("mysql"),
    [filter, search] = useState("");
  const sourceSpec = formats[i],
    isLog = sourceSpec.value === "SQL日志";
  const rows = (res?.candidates || []).filter((a) => match(a, filter));
  function update(text: string) {
    set(text);
    result(undefined);
    search("");
  }
  async function run() {
    start(true);
    result(undefined);
    search("");
    try {
      const b = await api("extract", {
        format: sourceSpec.value,
        name,
        content: source,
        dialect,
      });
      result(b);
    } catch (e: any) {
      toast(e.message);
    } finally {
      start(false);
    }
  }
  return (
    <>
      <Head>
        <button
          onClick={() => {
            title("");
            update("");
            setDialect("mysql");
          }}
          disabled={loading}
        >
          <RotateCcw size={15} />
          清空输入
        </button>
      </Head>
      <div className="input-kinds">
        {formats.map((f, j) => (
          <button
            key={f.value}
            aria-pressed={i === j}
            disabled={loading}
            onClick={() => {
              if (i !== j) {
                type(j);
                title("");
                update("");
              }
            }}
          >
            <f.icon size={20} />
            <span>
              <b>{f.title}</b>
              <small>{f.sub}</small>
            </span>
          </button>
        ))}
      </div>
      <div className="two reverse">
        <div className="card padded stack">
          <h2>
            {isLog ? "导入历史 SQL 日志" : "导入" + sourceSpec.title + "定义"}
          </h2>
          <div className="form source-details">
            <Field label={isLog ? "日志批次名称" : "来源名称"}>
              <input
                disabled={loading}
                maxLength={76}
                placeholder={"例如 " + sourceSpec.label}
                value={name}
                onChange={(e) => {
                  title(e.target.value);
                  result(undefined);
                }}
              />
            </Field>
            <Field label="SQL 方言">
              <select
                disabled={loading}
                value={dialect}
                onChange={(e) => {
                  setDialect(e.target.value);
                  result(undefined);
                }}
              >
                {Object.entries({
                  mysql: "MySQL",
                  hive: "Hive",
                  starrocks: "StarRocks",
                  clickhouse: "ClickHouse",
                  postgres: "PostgreSQL",
                }).map(([v, n]) => (
                  <option key={v} value={v}>
                    {n}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <div className="row">
            <b>{isLog ? "历史查询记录" : "源文件内容"}</b>
            <button
              disabled={loading}
              className="textlink right"
              onClick={() => {
                update(sourceSpec.example);
                title(sourceSpec.label);
              }}
            >
              填入示例
            </button>
            {i === 0 && (
              <button
                className="textlink"
                disabled={loading}
                onClick={() => {
                  update(fineForm);
                  title("渠道支付分析.frm");
                }}
              >
                FRM 示例
              </button>
            )}
            <LocalFile
              disabled={loading}
              history={isLog}
              set={(t, f) => {
                update(t);
                if (!name) title(f.slice(0, 76));
              }}
            />
          </div>
          <textarea
            rows={13}
            className="mono"
            disabled={loading}
            value={source}
            onChange={(e) => update(e.target.value)}
            placeholder={sourceSpec.hint}
          />
          <p className="hint">{sourceSpec.hint}</p>
          <div className="row">
            <small className={source.length > 500000 ? "warning" : ""}>
              {source.length.toLocaleString()} / 500,000 字符
            </small>
            <small className="right">仅静态解析</small>
          </div>
          <button
            className="primary"
            disabled={
              !source.trim() ||
              !name.trim() ||
              loading ||
              source.length > 500000
            }
            onClick={run}
          >
            <ScanSearch size={16} />
            {loading ? "正在解析" : "开始解析"}
          </button>
        </div>
        <div className="card padded stack">
          <div className="row">
            <h2>候选指标 · {res?.stats.metrics || 0}</h2>
            {res && (
              <button
                className="textlink right"
                onClick={() => download("候选指标-" + name + ".json", res)}
              >
                <Download size={15} />
                导出结果
              </button>
            )}
          </div>
          {res ? (
            <>
              <div className="parse-stats">
                {[
                  [isLog ? "日志条目" : "查询 / 度量", res.stats.total],
                  ["成功", res.stats.accepted],
                  [
                    isLog ? "合并重复" : "候选指标",
                    isLog ? res.stats.duplicates : res.stats.metrics,
                  ],
                  ["跳过", res.skipped],
                ].map(([k, v]) => (
                  <div key={k}>
                    <small>{k}</small>
                    <b>{v}</b>
                  </div>
                ))}
              </div>
              {res.form && <FormEvidence form={res.form} />}
              {res.skipped > 0 && (
                <details className="skip-details">
                  <summary>查看跳过原因</summary>
                  {Object.entries(res.reasons).map(([k, v]) => (
                    <p key={k}>
                      {k} · {v} 条
                    </p>
                  ))}
                </details>
              )}
              {!!res.stats.truncated && (
                <p className="notice warning">
                  本次仅显示和导出前 100 项，另有 {res.stats.truncated}{" "}
                  项，请拆分文件后继续解析。
                </p>
              )}
              {res.candidates.length > 3 && (
                <SearchBox value={filter} set={search} />
              )}
              {rows.map((a, j) => (
                <div className="candidate" key={j}>
                  <div className="row">
                    <Name a={a} />
                    {isLog && (
                      <span className="tag right">
                        出现 {a.provenance?.frequency} 次
                      </span>
                    )}
                  </div>
                  <p className="hint">
                    {a.origin}
                    {a.provenance?.dataset &&
                    !a.origin.endsWith(a.provenance.dataset)
                      ? " / " + a.provenance.dataset
                      : ""}
                  </p>
                  <p>{a.description}</p>
                  <Code
                    text={a.formula + (a.filters ? "\nWHERE " + a.filters : "")}
                  />
                  {!!a.dimensions?.length && (
                    <div className="tags">
                      {a.dimensions.map((d) => (
                        <span key={d}>{d}</span>
                      ))}
                    </div>
                  )}
                  <p className="hint">
                    建议同义词　{a.aliases.join("、") || "请补充"}
                  </p>
                  {a.warnings?.map((w) => (
                    <p key={w} className="warning">
                      {w}
                    </p>
                  ))}
                  <button className="textlink" onClick={() => edit(a)}>
                    核对口径并提交 <ArrowRight size={15} />
                  </button>
                </div>
              ))}
              {!rows.length && <Empty />}
            </>
          ) : (
            <Empty>解析后可核对来源、业务语义与同义词</Empty>
          )}
        </div>
      </div>
    </>
  );
}

const template = {
  source: "订单中心",
  engine: "PostgreSQL",
  domain: "交易域",
  level: 1,
  tables: [
    {
      code: "public.orders",
      name: "业务订单",
      description: "业务系统订单明细",
      columns: [
        { name: "order_no", type: "text", comment: "订单编号" },
        { name: "total", type: "numeric", comment: "订单金额" },
      ],
    },
  ],
};
function Importer() {
  const { reload, toast, close } = useHub();
  const [text, set] = useState("");
  async function submit() {
    try {
      const b = await api("snapshots", JSON.parse(text));
      await reload();
      toast("同步完成，" + b.total + " 张表中有 " + b.changed + " 张变更");
      close();
    } catch (e: any) {
      toast(e instanceof SyntaxError ? "JSON 格式有误" : e.message);
    }
  }
  return (
    <Dialog title="导入元数据快照" wide>
      <div className="stack">
        <p>
          使用采集工具 collector.py 在数据源侧生成
          JSON，或按模板整理字段定义。只导入表结构与说明，不上传业务行和连接凭据。
        </p>
        <div className="row">
          <button onClick={() => download("snapshot.json", template)}>
            <Download size={15} />
            下载模板
          </button>
          <button
            className="textlink right"
            onClick={() => set(JSON.stringify(template, null, 2))}
          >
            填入示例
          </button>
          <LocalFile set={(t) => set(t)} />
        </div>
        <textarea
          className="mono"
          rows={14}
          placeholder="粘贴 JSON 元数据"
          value={text}
          onChange={(e) => set(e.target.value)}
        />
        <small>
          同来源同编码的变更会生成新版本，并将关联指标标为待复核。未出现的表会保留。
        </small>
        <button className="primary" disabled={!text.trim()} onClick={submit}>
          确认同步
        </button>
      </div>
    </Dialog>
  );
}
export function Sources() {
  const { data, admin, dialog, inspect } = useHub();
  const [q, set] = useState("");
  const sources: Record<string, Asset[]> = {};
  for (const a of data.assets)
    if (a.kind === "table")
      (sources[a.engine + " · " + a.origin] ??= []).push(a);
  return (
    <>
      <Head>
        {admin && (
          <button className="primary" onClick={() => dialog(<Importer />)}>
            <Upload size={16} />
            导入元数据
          </button>
        )}
      </Head>
      <div className="card">
        <div className="tools">
          <SearchBox value={q} set={set} placeholder="搜索数据源、引擎或表名" />
          <small className="right">
            已接入 {Object.keys(sources).length} 个来源
          </small>
        </div>
        {Object.entries(sources)
          .filter(
            ([k, arr]) =>
              k.toLowerCase().includes(q.toLowerCase()) ||
              arr.some((a) => match(a, q)),
          )
          .map(([k, arr]) => (
            <details className="source" key={k}>
              <summary>
                <span className="symbol">
                  <Database size={19} />
                </span>
                <b>{arr[0].origin}</b>
                <span className="tag">{arr[0].engine}</span>
                <small className="right">{arr.length} 张表</small>
                <ChevronRight size={16} />
              </summary>
              {arr.map((a) => (
                <button
                  key={a.code}
                  className="source-item"
                  onClick={() => inspect(a.code)}
                >
                  <Name a={a} />
                  <small>
                    {a.column_count} 个字段　·　v{a.version}　·　
                    {time(a.updated)}
                  </small>
                </button>
              ))}
            </details>
          ))}
        {!Object.keys(sources).length && (
          <Empty>从数据源导入首份表结构快照</Empty>
        )}
      </div>
    </>
  );
}
