import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Check,
  ChevronRight,
  Braces,
  BookOpen,
  Database,
  Download,
  FileUp,
  History,
  Layers3,
  ShieldCheck,
  Sparkles,
  Trash2,
  Plus,
  Table2,
  X,
} from "lucide-react";
import {
  api,
  download,
  Head,
  time,
  useHub,
  split,
  kinds,
  Kind,
  Asset,
} from "./base";
import "./initialize.css";

type Item = Record<string, any>;
type Bucket = "metrics" | "dimensions" | "knowledge";
type Bundle = {
  name: string;
  owner: string;
  snapshots: Item[];
  metrics: Item[];
  dimensions: Item[];
  knowledge: Item[];
  assisted?: boolean;
};
type Provider = {
  id: string;
  host: string;
  model: string;
  configured: boolean;
};
const names = { metrics: "指标", dimensions: "维度", knowledge: "业务知识" };
const statuses: Record<string, string> = {
  pending: "待审核",
  published: "已发布",
  rejected: "已退回",
};
const verbs: Record<string, string> = {
  create: "新增",
  update: "更新",
  keep: "不变",
};
const fmt = (x: unknown) => JSON.stringify(x, null, 2);
const blank = (owner: string): Bundle => ({
  name: "企业语义资产",
  owner,
  snapshots: [],
  metrics: [],
  dimensions: [],
  knowledge: [],
});
function snapshots(assets: Asset[]) {
  const groups = new Map<string, Item>();
  for (const t of assets) {
    const key = fmt([t.origin, t.engine, t.domain, t.level]);
    if (!groups.has(key))
      groups.set(key, {
        source: t.origin,
        engine: t.engine,
        domain: t.domain,
        level: t.level,
        tables: [],
      });
    groups.get(key)!.tables.push({
      name: t.name,
      code: t.code,
      columns: t.columns,
      description: t.description,
    });
  }
  return [...groups.values()];
}

function Diff({ changes }: { changes: Item[] }) {
  return (
    <>
      <div className="init-counts">
        {Object.entries(verbs).map(([v, label]) => (
          <span key={v}>
            <b>{changes.filter((x) => x.action === v).length}</b>
            {label}
          </span>
        ))}
      </div>
      <div className="init-scroll">
        <table>
          <thead>
            <tr>
              <th>语义资产</th>
              <th>类型</th>
              <th>变更</th>
              <th>版本</th>
              <th>依赖 / 关联指标</th>
            </tr>
          </thead>
          <tbody>
            {changes.map((x) => (
              <tr key={x.code}>
                <td>
                  <strong>{x.name}</strong>
                  <small>{x.code}</small>
                </td>
                <td>
                  {kinds[x.kind as Kind].name}
                  {x.members > 0 && " · " + x.members + " 个值"}
                </td>
                <td className={"diff-" + x.action}>{verbs[x.action]}</td>
                <td>
                  {x.base ? "v" + x.base : "—"}
                  {x.action !== "keep" && " → v" + (x.base + 1)}
                </td>
                <td>
                  {Object.entries({ ...x.dependencies, ...x.targets }).map(
                    ([k, v]) => (
                      <small key={k}>
                        {k} · v{String(v)}
                      </small>
                    ),
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Members({
  members,
  save,
}: {
  members: Item[];
  save: (members: Item[]) => void;
}) {
  const [active, toggle] = useState(false),
    [page, move] = useState(0);
  const index = Math.min(page, Math.max(0, Math.ceil(members.length / 10) - 1));
  const start = index * 10;
  const edit = (n: number, v: Item) =>
    save(members.map((x, i) => (i === n ? { ...x, ...v } : x)));
  return (
    <details onToggle={(e) => toggle(e.currentTarget.open)}>
      <summary>维度值与权限 · {members.length} 项</summary>
      {active && (
        <>
          <p>
            管理员始终可见。新增成员默认仅管理员可见。批量采集可通过只读视图完成。
          </p>
          {members.slice(start, start + 10).map((v, i) => {
            const n = start + i;
            const roles: string[] = v.roles || ["admin"];
            return (
              <div key={n} className="init-member">
                <div className="init-grid">
                  <label>
                    标准编码
                    <input
                      value={v.code}
                      onChange={(e) => edit(n, { code: e.target.value })}
                    />
                  </label>
                  <label>
                    展示名称
                    <input
                      value={v.name}
                      onChange={(e) => edit(n, { name: e.target.value })}
                    />
                  </label>
                  <label>
                    成员别名
                    <input
                      key={fmt(v.aliases)}
                      defaultValue={(v.aliases || []).join("，")}
                      onBlur={(e) =>
                        edit(n, { aliases: split(e.target.value) })
                      }
                    />
                  </label>
                  <label>
                    上级名称
                    <input
                      value={v.parent || ""}
                      onChange={(e) =>
                        edit(n, { parent: e.target.value || null })
                      }
                    />
                  </label>
                </div>
                <div className="init-checks">
                  {[
                    ["viewer", "分析师"],
                    ["editor", "数据开发"],
                    ["agent", "Agent"],
                  ].map(([id, name]) => (
                    <label key={id}>
                      <input
                        type="checkbox"
                        checked={roles.includes(id)}
                        onChange={(e) => {
                          const next = e.target.checked
                            ? [...roles, id]
                            : roles.filter((k) => k !== id);
                          edit(n, { roles: next.length ? next : ["admin"] });
                        }}
                      />
                      {name}
                    </label>
                  ))}
                  <button
                    className="plain right"
                    onClick={() => save(members.filter((_, k) => k !== n))}
                  >
                    移除成员
                  </button>
                </div>
              </div>
            );
          })}
          <div className="row">
            <button
              disabled={members.length >= 500}
              onClick={() => {
                move(Math.floor(members.length / 10));
                save([...members, { code: "", name: "", roles: ["admin"] }]);
              }}
            >
              <Plus size={14} />
              添加维度值
            </button>
            {members.length > 10 && (
              <>
                <button
                  className="right"
                  disabled={!index}
                  onClick={() => move(index - 1)}
                >
                  上一页
                </button>
                {index + 1} / {Math.ceil(members.length / 10)}
                <button
                  disabled={start + 10 >= members.length}
                  onClick={() => move(index + 1)}
                >
                  下一页
                </button>
              </>
            )}
          </div>
        </>
      )}
    </details>
  );
}

function EditList({
  bundle,
  bucket,
  update,
}: {
  bundle: Bundle;
  bucket: Bucket;
  update: (b: Bundle) => void;
}) {
  const row = (i: number, patch: Item) =>
    update({
      ...bundle,
      [bucket]: bundle[bucket].map((v, n) =>
        n === i ? { ...v, ...patch } : v,
      ),
    });
  function remove(i: number) {
    const code = bundle[bucket][i].code;
    const next = {
      ...bundle,
      [bucket]: bundle[bucket].filter((_, n) => n !== i),
    };
    if (bucket === "metrics")
      for (const k of ["dimensions", "knowledge"] as const)
        next[k] = next[k].map((x) => ({
          ...x,
          targets: x.targets?.filter((t: string) => t !== code),
        }));
    update(next);
  }
  return (
    <div className="init-list">
      {!bundle[bucket].length && (
        <p className="init-empty">
          暂无{names[bucket]}
          。可在定义文件中补充，或导入包含相关定义的初始化包。
        </p>
      )}
      {bundle[bucket].map((x, i) => {
        const input = (key: string, label: string, area = false) => (
          <label>
            {label}
            {area ? (
              <textarea
                rows={2}
                value={x[key] ?? ""}
                onChange={(e) => row(i, { [key]: e.target.value })}
              />
            ) : (
              <input
                value={x[key] ?? ""}
                onChange={(e) => row(i, { [key]: e.target.value })}
              />
            )}
          </label>
        );
        return (
          <article key={x.code + "-" + bucket}>
            <div className="row">
              <strong>{x.code}</strong>
              <small>
                {bucket === "metrics"
                  ? x.origin || "已定义"
                  : bucket === "dimensions"
                    ? x.lookup
                      ? "关联维表"
                      : "事实表直取"
                    : "业务资料"}
              </small>
              <button
                className="plain right"
                title="从本次导入移除"
                onClick={() => remove(i)}
              >
                <Trash2 size={16} /> 移除
              </button>
            </div>
            <div className="init-grid">
              {input("name", "名称")}
              <label>
                同义词 · 逗号分隔
                <input
                  key={fmt(x.aliases)}
                  defaultValue={(x.aliases || []).join("，")}
                  onBlur={(e) => {
                    const aliases = split(e.target.value);
                    if (fmt(aliases) !== fmt(x.aliases || []))
                      row(i, { aliases });
                  }}
                />
              </label>
              {bucket === "metrics" ? (
                <>
                  {input("formula", "计算公式")}
                  {input("filters", "过滤条件")}
                  {input("grain", "统计粒度")}
                  {input("unit", "计量单位")}
                  {input("time_field", "时间字段")}
                  {input("description", "业务口径", true)}
                </>
              ) : (
                <>
                  {bucket === "dimensions" ? (
                    <div className="span">
                      <strong>
                        {x.fact}.{x.column}
                      </strong>
                      {x.lookup &&
                        " → " +
                          x.lookup.table +
                          "（" +
                          x.lookup.key +
                          " → " +
                          x.lookup.label +
                          "）"}
                      <Members
                        members={x.members || []}
                        save={(members) => row(i, { members })}
                      />
                    </div>
                  ) : (
                    <>
                      {input("source", "文档名称")}
                      {input("revision", "版本")}
                      {input("section", "章节")}
                      {input("content", "规则原文或摘要", true)}
                    </>
                  )}
                  <div className="span">
                    适用指标
                    <div className="init-checks">
                      {bundle.metrics.map((m) => (
                        <label key={m.code}>
                          <input
                            type="checkbox"
                            checked={x.targets?.includes(m.code) || false}
                            onChange={(e) =>
                              row(i, {
                                targets: e.target.checked
                                  ? [...(x.targets || []), m.code]
                                  : x.targets.filter(
                                      (t: string) => t !== m.code,
                                    ),
                              })
                            }
                          />
                          {m.name}
                        </label>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </div>
            {x.sources && <small>来源　{x.sources.join("、")}</small>}
          </article>
        );
      })}
      {bucket === "knowledge" && (
        <button
          onClick={() =>
            update({
              ...bundle,
              knowledge: [
                ...bundle.knowledge,
                {
                  name: "",
                  code: "policy_" + Date.now(),
                  source: "",
                  section: "",
                  revision: "",
                  content: "",
                  targets:
                    bundle.metrics.length === 1 ? [bundle.metrics[0].code] : [],
                  level: Math.max(
                    1,
                    ...bundle.metrics.map((x) => x.level || 1),
                  ),
                },
              ],
            })
          }
        >
          <Plus size={16} />
          添加业务知识
        </button>
      )}
    </div>
  );
}

export function Initialize() {
  const { data, go, toast, reload } = useHub();
  const [b, set] = useState<Bundle>(() => blank(data.user)),
    [step, stage] = useState(0),
    [tab, show] = useState<Bucket>("metrics");
  const [batch, open] = useState<Item>(),
    [history, list] = useState<Item[]>([]),
    [note, remark] = useState(""),
    [preview, plan] = useState<Item>();
  const [cfg, configure] = useState<{
    enabled: boolean;
    providers: Provider[];
  }>({ enabled: false, providers: [] });
  const [provider, select] = useState(""),
    [model, choose] = useState(""),
    [key, secret] = useState(""),
    [comments, include] = useState(false),
    [ai, toggle] = useState(false);
  const [raw, edit] = useState<string>(),
    [err, fail] = useState(""),
    [busy, wait] = useState(""),
    [draft, discover] = useState<Item>();
  const file = useRef<HTMLInputElement>(null),
    stop = useRef(false);
  const assets = data.assets.filter(
    (a) => a.kind === "table" && a.columns?.length,
  );
  const rows = b.snapshots.flatMap((s) => s.tables || []),
    ready = !!(
      rows.length +
      b.metrics.length +
      b.knowledge.length +
      b.dimensions.length
    );
  const service = cfg.providers.find((p) => p.id === provider);
  const payload =
    draft?.fields.map(({ id, table, field, type, comment }: Item) => ({
      id,
      table,
      field,
      type,
      ...(comments ? { comment } : {}),
    })) || [];
  const [health, observe] = useState<Item>();
  const refresh = async () => {
    const [rows, checks] = await Promise.all([
      api("bootstrap/batches"),
      api("bootstrap/health"),
    ]);
    list(rows);
    observe(checks);
  };
  const change = (p: Provider) => {
    select(p.id);
    choose(p.model);
    secret("");
  };
  useEffect(() => {
    stop.current = false;
    Promise.all([api("bootstrap/config"), refresh()])
      .then(([c]) => {
        configure(c);
        if (c.providers.length)
          change(
            c.providers.find((x: Provider) => x.configured) || c.providers[0],
          );
      })
      .catch((e) => fail(e.message));
    return () => {
      stop.current = true;
    };
  }, []);
  function next(n: number) {
    stage(n);
    fail("");
    edit(undefined);
    document.querySelector("main")?.scrollTo(0, 0);
  }
  async function task(label: string, fn: () => Promise<void>) {
    wait(label);
    fail("");
    try {
      await fn();
    } catch (e: any) {
      fail(e.message || "请检查导入文件");
    } finally {
      wait("");
    }
  }
  async function load(value: Bundle) {
    const input = { ...blank(data.user), ...value };
    const found = await api("bootstrap/discover", input);
    set(input);
    discover(found);
    plan(undefined);
    open(undefined);
    next(0);
  }
  async function importFiles(files: File[]) {
    if (!files.length) return;
    if (files.reduce((a, f) => a + f.size, 0) > 7800000)
      throw Error("请将文件按业务域拆分至 7.8 MB 以内");
    const values = await Promise.all(
      files.map(async (f) => JSON.parse(await f.text())),
    );
    if (values.every((x) => x.tables))
      await load({ ...blank(data.user), snapshots: values });
    else if (values.length === 1) await load(values[0]);
    else throw Error("请选择一个初始化包，或一组元数据快照");
  }
  async function prepare(useAI: boolean) {
    let found = await api("bootstrap/discover", b);
    if (!useAI) secret("");
    if (useAI) {
      const advice: Item[] = [];
      stop.current = false;
      try {
        for (let i = 0; i < payload.length; i += 32) {
          if (stop.current) return;
          wait(
            "模型推理 " + (1 + i / 32) + " / " + Math.ceil(payload.length / 32),
          );
          const r = await api("bootstrap/infer", {
            provider,
            model,
            key: key || undefined,
            payload: payload.slice(i, i + 32),
          });
          advice.push(...r.suggestions);
        }
        if (stop.current) return;
        found = await api("bootstrap/enrich", { bundle: b, advice });
        toast("模型返回 " + advice.length + " 条有效建议，请核实后提交");
      } finally {
        secret("");
      }
    }
    const metrics = [...b.metrics, ...found.metrics],
      dimensions = [...b.dimensions, ...found.dimensions];
    set({ ...b, metrics, dimensions, assisted: !!(b.assisted || useAI) });
    show(
      metrics.length
        ? "metrics"
        : dimensions.length
          ? "dimensions"
          : "knowledge",
    );
    next(1);
  }
  async function detail(id: string) {
    open(await api("bootstrap/batches/" + id));
    remark("");
    next(4);
  }
  async function decide(action: string) {
    const r = await api("bootstrap/batches/" + batch!.id, { action, note });
    await Promise.all([refresh(), reload(), detail(r.id)]);
    toast(action === "approve" ? "已发布，可检索语义上下文" : "已退回批次");
  }
  const sample = async () => await api("bootstrap/example");
  const waiting = health?.pending || 0;
  const inHistory = step > 2;
  return (
    <>
      <Head title={inHistory ? "初始化记录" : "全量初始化"}>
        {inHistory ? (
          <button onClick={() => next(0)}>返回向导</button>
        ) : (
          <>
            <button
              onClick={() =>
                task("获取模板", async () =>
                  download("initialization.json", await sample()),
                )
              }
            >
              <Download size={16} />
              下载模板
            </button>
            <button
              onClick={() =>
                task("刷新记录", async () => {
                  await refresh();
                  next(3);
                })
              }
            >
              <History size={16} />
              批次记录{waiting > 0 && " · " + waiting}
            </button>
          </>
        )}
      </Head>
      <div className="init stack" aria-busy={!!busy}>
        {!inHistory && (
          <div className="init-steps card">
            {["导入数据", "校对语义", "预览与提交"].map((x, i) => (
              <div
                className={step === i ? "now" : step > i ? "done" : ""}
                key={x}
              >
                <span>{step > i ? <Check size={16} /> : i + 1}</span>
                {x}
                {i < 2 && <ChevronRight size={17} />}
              </div>
            ))}
          </div>
        )}
        <fieldset disabled={!!busy}>
          {step === 0 && (
            <>
              <div className="init-layout">
                <section className="card padded stack">
                  <div className="row">
                    <Layers3 size={19} color="#3167f5" />
                    <h2>选择数据来源</h2>
                    {ready && (
                      <button
                        className="textlink right"
                        onClick={() => {
                          set(blank(data.user));
                          discover(undefined);
                          secret("");
                          fail("");
                        }}
                      >
                        清空
                      </button>
                    )}
                  </div>
                  <input
                    hidden
                    ref={file}
                    type="file"
                    accept=".json"
                    multiple
                    onChange={(e) => {
                      const files = Array.from(e.target.files || []);
                      e.target.value = "";
                      task("解析文件", () => importFiles(files));
                    }}
                  />
                  {!ready ? (
                    <>
                      <button
                        className="init-drop"
                        onClick={() => file.current?.click()}
                        onDragOver={(e) => e.preventDefault()}
                        onDrop={(e) => {
                          e.preventDefault();
                          task("解析文件", () =>
                            importFiles(Array.from(e.dataTransfer.files)),
                          );
                        }}
                      >
                        <FileUp size={33} />
                        <strong>拖放 JSON 文件，或点击选择</strong>
                        <small>支持一个初始化包或多份元数据快照</small>
                      </button>
                      <div className="init-actions">
                        <button
                          disabled={!assets.length}
                          onClick={() =>
                            task("读取目录", () =>
                              load({
                                ...blank(data.user),
                                snapshots: snapshots(assets),
                              }),
                            )
                          }
                        >
                          <Database size={16} />
                          从现有目录载入 · {assets.length} 表
                        </button>
                        <button
                          onClick={() =>
                            task("准备示例", async () => load(await sample()))
                          }
                        >
                          <BookOpen size={16} />
                          加载零售示例
                        </button>
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="init-grid">
                        <label>
                          批次名称
                          <input
                            value={b.name}
                            onChange={(e) =>
                              set({ ...b, name: e.target.value })
                            }
                          />
                        </label>
                        <label>
                          负责人
                          <input
                            value={b.owner}
                            onChange={(e) =>
                              set({ ...b, owner: e.target.value })
                            }
                          />
                        </label>
                      </div>
                      <div className="init-files">
                        {b.snapshots.map((s, i) => (
                          <details key={i} open={i === 0}>
                            <summary>
                              {s.source} · {s.engine}　{s.domain}　
                              {s.tables.length} 张表
                            </summary>
                            {s.tables.map((t: Item) => (
                              <div className="row" key={t.code}>
                                <Table2 size={15} />
                                <span>
                                  {t.name} · {t.code}
                                </span>
                                <small className="right">
                                  {t.columns.length} 字段
                                </small>
                              </div>
                            ))}
                          </details>
                        ))}
                      </div>
                      <div className="row">
                        <button onClick={() => file.current?.click()}>
                          更换文件
                        </button>
                        <button
                          className="textlink"
                          onClick={() => edit(fmt(b))}
                        >
                          <Braces size={16} />
                          编辑定义文件
                        </button>
                      </div>
                    </>
                  )}
                </section>
                <aside className="card padded stack">
                  <div className="row">
                    <ShieldCheck size={20} color="#119778" />
                    <h2>{ready ? "导入概览" : "初始化范围"}</h2>
                  </div>
                  {ready ? (
                    <>
                      <div className="init-counts">
                        {[
                          ["数据表", rows.length],
                          ["指标", b.metrics.length],
                          ["维度", b.dimensions.length],
                          ["知识", b.knowledge.length],
                        ].map(([k, n]) => (
                          <span key={k}>
                            <b>{n}</b>
                            {k}
                          </span>
                        ))}
                      </div>
                      <p>
                        规则另外发现 {draft?.metrics.length} 个指标、
                        {draft?.dimensions.length} 个维度。下一步可逐项校对。
                      </p>
                    </>
                  ) : (
                    <>
                      <div>
                        <strong>01　盘点数据表</strong>
                        <p>
                          从已接入的目录或采集快照开始，按字段识别候选资产。
                        </p>
                      </div>
                      <div>
                        <strong>02　补充业务语义</strong>
                        <p>
                          校对指标公式、关联维表和维度值，引用企业制度与业务手册。
                        </p>
                      </div>
                    </>
                  )}
                  <small>
                    仅新增或更新本批次包含的资产。审核通过后统一发布。
                  </small>
                </aside>
              </div>
              <section className="card padded stack">
                <div className="row">
                  <Sparkles size={20} color="#7154d7" />
                  <h2>模型辅助建模</h2>
                  <small>可选</small>
                  <button
                    className="right"
                    aria-expanded={ai}
                    onClick={() => {
                      toggle(!ai);
                      secret("");
                    }}
                  >
                    {ai ? "收起配置" : "模型配置"}
                  </button>
                </div>
                {!ai ? (
                  <p>
                    为候选字段建议业务名称、同义词和口径说明。默认使用本地规则。
                  </p>
                ) : (
                  <>
                    {!cfg.enabled && (
                      <p className="notice warning">
                        演示环境只提供规则识别。私有部署后，管理员可通过 HTTPS
                        配置密钥。
                      </p>
                    )}
                    <div className="init-grid">
                      <label>
                        服务商
                        <select
                          value={provider}
                          onChange={(e) =>
                            change(
                              cfg.providers.find(
                                (p) => p.id === e.target.value,
                              )!,
                            )
                          }
                        >
                          {cfg.providers.map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.id} · {p.host}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        模型
                        <input
                          value={model}
                          onChange={(e) => choose(e.target.value)}
                        />
                      </label>
                      <label>
                        API Key
                        <input
                          type="password"
                          autoComplete="off"
                          disabled={!cfg.enabled}
                          placeholder={
                            service?.configured
                              ? "已配置服务端密钥"
                              : "本次使用，不保存"
                          }
                          value={key}
                          onChange={(e) => secret(e.target.value)}
                        />
                      </label>
                      <div className="init-checks">
                        <label>
                          <input
                            type="checkbox"
                            checked={comments}
                            onChange={(e) => include(e.target.checked)}
                          />
                          允许发送字段注释
                        </label>
                      </div>
                    </div>
                    <details>
                      <summary>
                        查看将发送到 {service?.host} 的 {payload.length} 个字段
                      </summary>
                      <pre>{fmt(payload)}</pre>
                    </details>
                    <small>
                      不发送样本行、维度值或业务文档。确认有权向该服务提供上述元数据后，再启动推理。
                    </small>
                    <button
                      className="primary"
                      disabled={
                        !cfg.enabled ||
                        !payload.length ||
                        payload.length > 500 ||
                        !model ||
                        !(service?.configured || key)
                      }
                      onClick={() => task("准备推理", () => prepare(true))}
                    >
                      使用模型生成建议
                    </button>
                    {payload.length > 500 && (
                      <small>
                        模型辅助每批最多 500 个字段，请分批导入或使用规则。
                      </small>
                    )}
                  </>
                )}
              </section>
              <div className="init-foot">
                <small>第 1 步，共 3 步</small>
                <button
                  className="primary"
                  disabled={!ready || !b.name.trim() || !b.owner.trim()}
                  onClick={() => task("生成建议", () => prepare(false))}
                >
                  使用规则继续
                  <ArrowRight size={16} />
                </button>
              </div>
            </>
          )}
          {step === 1 && (
            <section className="card stack padded">
              <div className="row">
                <h2>校对语义定义</h2>
                <button
                  className="right"
                  onClick={() => download("semantic-draft.json", b)}
                >
                  <Download size={15} />
                  导出草稿
                </button>
                <button onClick={() => edit(fmt(b))}>
                  <Braces size={15} />
                  编辑定义文件
                </button>
              </div>
              <p>
                请核对统计范围、单位与去重粒度。展开维度值可配置角色权限。复杂映射可在定义文件中调整。
              </p>
              <div className="init-tabs">
                {(Object.keys(names) as Bucket[]).map((k) => (
                  <button
                    key={k}
                    className={tab === k ? "primary" : ""}
                    onClick={() => show(k)}
                  >
                    {names[k]} · {b[k].length}
                  </button>
                ))}
              </div>
              <EditList bundle={b} bucket={tab} update={set} />
              <div className="init-foot">
                <button onClick={() => task("检查定义", () => load(b))}>
                  上一步
                </button>
                <button
                  className="primary"
                  onClick={() =>
                    task("校验中", async () => {
                      plan(await api("bootstrap/preview", b));
                      next(2);
                    })
                  }
                >
                  预览变更
                  <ArrowRight size={16} />
                </button>
              </div>
            </section>
          )}
          {step === 2 && preview && (
            <section className="card padded stack">
              <h2>{b.name}</h2>
              <Diff changes={preview.changes} />
              <small>
                指纹 {preview.digest.slice(0, 16)} ·{" "}
                {b.assisted ? "含模型建议" : "本地建模"} ·
                发布前将复查所有依赖版本
              </small>
              <div className="init-foot">
                <button onClick={() => next(1)}>上一步</button>
                <button
                  className="primary"
                  disabled={!preview.changed}
                  onClick={() =>
                    task("提交中", async () => {
                      const r = await api("bootstrap/submit", {
                        bundle: b,
                        digest: preview.digest,
                      });
                      await refresh();
                      await detail(r.id);
                    })
                  }
                >
                  {preview.changed
                    ? "提交审核 · " + preview.changed + " 项"
                    : "全部已是最新版本"}
                </button>
              </div>
            </section>
          )}
          {step === 3 && (
            <section className="card padded stack">
              <h2>目录健康检查</h2>
              {health && (
                <div className="init-counts">
                  {[
                    ["待审批次", health.pending],
                    ["待复核资产", health.stale_assets],
                    ["失效关联", health.invalidated_links],
                    ["未绑定维度", health.unbound_dimensions],
                    ["非有效期知识", health.inactive_knowledge],
                  ].map(([label, count]) => (
                    <span key={label}>
                      <b>{count}</b>
                      {label}
                    </span>
                  ))}
                </div>
              )}
              <h2>最近 100 个批次</h2>
              {!history.length && <p>暂无提交记录</p>}
              {history.map((x) => (
                <button
                  className="init-hist"
                  key={x.id}
                  onClick={() => task("加载批次", () => detail(x.id))}
                >
                  <strong>{x.name}</strong>
                  <small>
                    {x.author} · {time(x.created)} · {x.changed} 项
                  </small>
                  <span className="right">{statuses[x.status]}</span>
                  <ChevronRight size={15} />
                </button>
              ))}
            </section>
          )}
          {step === 4 && batch && (
            <section className="card padded stack">
              <div className="row">
                <button className="textlink" onClick={() => next(3)}>
                  全部批次
                </button>
                <ChevronRight size={15} />
                <h2>
                  {batch.name} · {statuses[batch.status]}
                </h2>
              </div>
              <p>
                {batch.author} · {time(batch.created)} · {batch.id.slice(0, 16)}{" "}
                {batch.bundle.assisted && " · 含模型建议"}
              </p>
              <Diff changes={batch.changes} />
              <details>
                <summary>核对完整定义与成员权限</summary>
                <pre>{fmt(batch.bundle)}</pre>
              </details>
              <div className="row">
                <button onClick={() => download("bundle.json", batch.bundle)}>
                  <Download size={16} />
                  导出批次
                </button>
                <button
                  onClick={() => task("读取批次", () => load(batch.bundle))}
                >
                  基于此批次更新
                </button>
              </div>
              {batch.status === "pending" ? (
                <>
                  <p className="notice">
                    {data.demo
                      ? "演示模式可自行审核。"
                      : "须由另一位管理员复核后发布。"}
                  </p>
                  <textarea
                    placeholder="审核意见，退回时必填"
                    maxLength={300}
                    value={note}
                    onChange={(e) => remark(e.target.value)}
                  />
                  <div className="init-foot">
                    <button
                      disabled={!note.trim()}
                      onClick={() => task("退回中", () => decide("reject"))}
                    >
                      退回
                    </button>
                    <button
                      className="primary"
                      disabled={!data.demo && data.user === batch.author}
                      onClick={() => task("发布中", () => decide("approve"))}
                    >
                      <Check size={16} />
                      审核并发布
                    </button>
                  </div>
                </>
              ) : (
                <p>
                  审核人 {batch.reviewer} · {time(batch.reviewed)}　{batch.note}
                </p>
              )}
              {batch.status === "published" && (
                <div className="init-foot">
                  <button onClick={() => go("catalog")}>查看目录</button>
                  {batch.bundle.metrics.length > 0 && (
                    <button
                      onClick={() =>
                        go("releases", batch.bundle.metrics[0].code)
                      }
                    >
                      进入发布中心
                    </button>
                  )}
                  {batch.bundle.metrics.length > 0 && (
                    <button
                      className="primary"
                      onClick={() => go("agent", batch.bundle.metrics[0].code)}
                    >
                      验证 Agent 上下文
                      <ArrowRight size={16} />
                    </button>
                  )}
                </div>
              )}
            </section>
          )}
          {raw !== undefined && (
            <section
              className="init-modal"
              role="dialog"
              aria-label="编辑定义文件"
            >
              <div className="card stack padded">
                <div className="row">
                  <h2>编辑定义文件</h2>
                  <button
                    className="plain right"
                    aria-label="关闭"
                    onClick={() => {
                      edit(undefined);
                      fail("");
                    }}
                  >
                    <X size={18} />
                  </button>
                </div>
                <textarea
                  rows={16}
                  aria-label="JSON"
                  spellCheck={false}
                  value={raw}
                  onChange={(e) => edit(e.target.value)}
                />
                {err && (
                  <p role="alert" className="notice warning">
                    {err}
                  </p>
                )}
                <button
                  className="primary"
                  onClick={() =>
                    task("校验中", async () => {
                      const obj = JSON.parse(raw);
                      await load(obj);
                      next(step);
                    })
                  }
                >
                  校验并应用
                </button>
              </div>
            </section>
          )}
        </fieldset>
        {!!err && raw === undefined && (
          <div className="init-status notice warning" role="alert">
            {err}
          </div>
        )}
        {!!busy && (
          <div className="init-status notice" role="status">
            {busy}…{" "}
            {busy.startsWith("模型") && (
              <button
                onClick={() => {
                  stop.current = true;
                  wait("本次返回后停止");
                }}
              >
                停止后续调用
              </button>
            )}
          </div>
        )}
      </div>
    </>
  );
}
