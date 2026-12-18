import { QueryDialog } from "./releases";
import { useState } from "react";
import {
  Send,
  Bot,
  ArrowRight,
  Plus,
  X,
  ChartSpline,
  Download,
  Network,
  Braces,
  Play,
} from "lucide-react";
import {
  Asset,
  useHub,
  Head,
  Empty,
  Picker,
  Name,
  Code,
  Field,
  Dialog,
  download,
  api,
} from "./base";

export function Agent() {
  const { focus, all, go, toast, data, dialog } = useHub();
  const target = all[focus]?.kind === "metric" ? all[focus] : undefined;
  const [q, set] = useState(
      target?.code === "retail.paid"
        ? "上周东区手机端的零售回款"
        : target
          ? "如何统计" + target.name + "？"
          : "",
    ),
    [answer, respond] = useState<any>(),
    [raw, toggle] = useState(false),
    [busy, start] = useState(false);
  const ask = async (text: string, code?: string) => {
    start(true);
    set(text);
    try {
      respond(await api("agent/context", { question: text, code: code || "" }));
    } catch (e: any) {
      toast(e.message);
    } finally {
      start(false);
    }
  };
  return (
    <>
      <Head>
        <button
          onClick={() =>
            dialog(
              <Dialog title="Agent 接入">
                <p>
                  通过服务端使用授权身份调用。调试页沿用你当前的权限，服务令牌遵循
                  Agent 服务角色的授权范围。
                </p>
                <Code
                  text={
                    "POST /api/agent/context\nAuthorization: Bearer <服务令牌>\nContent-Type: application/json\n\n" +
                    JSON.stringify(
                      { question: "最近七天 GMV 如何统计？", limit: 5 },
                      null,
                      2,
                    )
                  }
                />
                <p>
                  matched 仅说明口径命中，执行前仍需校验约束和权限。clarify
                  需确认指标或维度值，no_match 应补问。归因接口为 POST
                  /api/agent/attribution，完整字段见 /openapi.json。
                </p>
              </Dialog>,
            )
          }
        >
          <Braces size={16} />
          API 接入
        </button>
      </Head>
      <div className="card padded stack">
        <div className="row">
          <Bot size={21} color="#356bff" />
          <h2>语义上下文检索</h2>
          <small className="right">当前身份 · {data.role.name}</small>
        </div>
        <form
          className="agent-form"
          onSubmit={(e) => {
            e.preventDefault();
            ask(q);
          }}
        >
          <input
            placeholder="输入业务问题，如「上周 GMV 为什么下降？」"
            value={q}
            onChange={(e) => set(e.target.value)}
          />
          <button className="primary" disabled={!q.trim() || busy}>
            <Send size={15} />
            检索上下文
          </button>
        </form>
        <div className="tags">
          {all["retail.paid"] && (
            <button
              className="tag"
              onClick={() => ask("上周东区手机端的零售回款")}
            >
              上周东区手机端的零售回款
            </button>
          )}
          {data.assets
            .filter((a) => a.kind === "metric" && !a.stale)
            .sort((a) => (a.code === "pay_amount" ? -1 : 1))
            .slice(0, 4)
            .map((a, i) => {
              const s =
                i === 0
                  ? "上周" + (a.aliases[0] || a.name) + "为什么下降？"
                  : a.name + "如何计算？";
              return (
                <button key={a.code} className="tag" onClick={() => ask(s)}>
                  {s}
                </button>
              );
            })}
        </div>
      </div>
      <div className="card padded stack results">
        <div className="row">
          <h2>检索结果</h2>
          {answer && (
            <>
              <small>{answer.matched_count} 个匹配</small>
              <button className="textlink right" onClick={() => toggle(!raw)}>
                {raw ? "结构化视图" : "查看 JSON"}
              </button>
              <button
                className="textlink"
                onClick={() => download("context.json", answer)}
              >
                导出
              </button>
            </>
          )}
        </div>
        {!answer ? (
          <Empty>输入问题，检查 Agent 能获取的指标口径、血缘和分析规则</Empty>
        ) : raw ? (
          <Code text={JSON.stringify(answer, null, 2)} />
        ) : (
          <>
            <p
              className={
                "notice " + (answer.status !== "matched" ? "warning" : "")
              }
            >
              {answer.guidance}
            </p>
            {answer.items.map((obj: any) => {
              const a: Asset = obj.metric;
              return (
                <div className="candidate stack" key={a.code}>
                  <div className="row">
                    <Name a={a} />
                    <small>
                      命中「{obj.match}」 · v{a.version}
                      {answer.recommended === a.code
                        ? " · 精确匹配，建议核对"
                        : ""}
                    </small>
                    {answer.status === "clarify" && answer.matched_count > 1 ? (
                      <button
                        className="primary right"
                        onClick={() => ask(answer.question, a.code)}
                      >
                        确认此指标
                      </button>
                    ) : (
                      <button
                        className="textlink right"
                        onClick={() => go("graph", a.code)}
                      >
                        <Network size={15} />
                        查看图谱
                      </button>
                    )}
                  </div>
                  <p>{a.description}</p>
                  <Code
                    text={a.formula + (a.filters ? "\nWHERE " + a.filters : "")}
                  />
                  <dl>
                    <dt>粒度 / 单位</dt>
                    <dd>
                      {a.grain} / {a.unit}
                    </dd>
                    {a.time_field && (
                      <>
                        <dt>时间字段</dt>
                        <dd>{a.time_field}</dd>
                      </>
                    )}
                    <dt>分析维度</dt>
                    <dd>{a.dimensions?.join("、") || "未定义"}</dd>
                    <dt>依赖来源</dt>
                    <dd>
                      {obj.lineage
                        .map((s: Asset) => s.code + " · v" + s.version)
                        .join("，")}
                    </dd>
                  </dl>
                  {obj.dimension_context?.map((d: any) => (
                    <section key={d.id} className="init-evidence">
                      <strong>
                        {d.name} · {d.path.lookup ? "关联维表" : "事实表直取"}
                      </strong>
                      <small>
                        {d.path.fact}.{d.path.column}
                        {d.path.lookup &&
                          " → " +
                            d.path.lookup.table +
                            "." +
                            d.path.lookup.label}
                      </small>
                      <div className="tags">
                        {d.members.map((v: any) => (
                          <span key={v.code}>
                            {v.matched} → {v.name} · {v.code}
                          </span>
                        ))}
                        {d.ambiguous && <b>需确认范围</b>}
                      </div>
                    </section>
                  ))}
                  {obj.knowledge?.map((k: any) => (
                    <section key={k.code} className="init-evidence">
                      <strong>{k.title}</strong>
                      <p>{k.summary}</p>
                      <small>
                        {k.source} · {k.revision} · {k.section}
                      </small>
                    </section>
                  ))}
                  {!!obj.relations.length && (
                    <div className="tags">
                      {obj.relations.map((e: any) => (
                        <span key={e.id} title={e.note}>
                          {e.label} · {e.name}
                        </span>
                      ))}
                    </div>
                  )}
                  {obj.execution && answer.status === "matched" && (
                    <button
                      className="primary"
                      onClick={() =>
                        dialog(
                          <QueryDialog
                            metric={a.code}
                            release={obj.execution.release}
                            hints={Object.fromEntries(
                              (obj.dimension_context || [])
                                .filter(
                                  (d: any) =>
                                    !d.ambiguous && d.members.length === 1,
                                )
                                .map((d: any) => [d.id, d.members[0].code]),
                            )}
                          />,
                        )
                      }
                    >
                      确认查询范围
                      <ArrowRight size={15} />
                    </button>
                  )}
                  {eligible(a) && answer.status === "matched" && (
                    <button
                      className="textlink"
                      onClick={() => go("analysis", a.code)}
                    >
                      按维度分析波动 <ArrowRight size={16} />
                    </button>
                  )}
                </div>
              );
            })}
          </>
        )}
      </div>
    </>
  );
}
function eligible(a: Asset) {
  return (
    a.kind === "metric" &&
    !a.stale &&
    !!a.dimensions?.length &&
    /^\s*SUM\s*\(\s*[\w.]+\s*\)\s*$/i.test(a.formula || "")
  );
}
const demoRows = [
  ["App", "528000", "441000"],
  ["小程序", "312000", "296000"],
  ["线下门店", "160000", "173000"],
];
const blank = () => [["", "", ""]];
const fmt = (n: number | null) =>
  n === null ? "—" : n.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
const pct = (n: number | null) => (n === null ? "—" : fmt(n) + "%");
export function Analysis() {
  const { data, all, focus, toast } = useHub();
  const list = data.assets.filter(eligible);
  const first =
    list.find((a) => a.code === focus) ||
    list.find((a) => a.code === "pay_amount") ||
    list[0];
  const [code, pick] = useState(first?.code),
    [dim, choose] = useState(first?.dimensions?.[0] || ""),
    [period, title] = useState("本周对比上周");
  const example = code === "pay_amount" && dim === "销售渠道" && data.demo;
  const [rows, values] = useState(example ? demoRows : blank()),
    [factors, observations] = useState<Record<string, string[]>>(
      example
        ? { pay_orders: ["10000", "9400"], pay_aov: ["100", "96.8085"] }
        : {},
    );
  const [product, mode] = useState(example);
  const [result, set] = useState<any>(),
    [sample, mark] = useState(example);
  const a = all[code];
  const links = data.edges.filter(
    (e) =>
      e.dst === code &&
      ["计算因子", "影响因素"].includes(e.label) &&
      !all[e.src].stale,
  );
  const clear = () => {
    set(undefined);
    mark(false);
  };
  const reset = () => {
    mode(false);
    clear();
    values(blank());
    observations({});
  };
  async function analyze(e: React.FormEvent) {
    e.preventDefault();
    const f: Record<string, any> = {};
    for (const [k, v] of Object.entries(factors)) {
      if (v[0] && v[1])
        f[k] = { segment: all[k].name, previous: +v[0], current: +v[1] };
      else if (v[0] || v[1]) return toast("请同时填写因素的基期和本期值");
    }
    const b = {
      code,
      period,
      product,
      dimension: dim,
      rows: rows.map(([segment, p, c]) => ({
        segment,
        previous: +p,
        current: +c,
      })),
      factors: f,
    };
    try {
      set(await api("agent/attribution", b));
    } catch (e: any) {
      toast(e.message);
    }
  }
  if (!a)
    return (
      <>
        <Head />
        <div className="card">
          <Empty>需要包含分析维度的已发布 SUM 指标</Empty>
        </div>
      </>
    );
  return (
    <>
      <Head>
        {result && (
          <button onClick={() => download("归因分析.json", result)}>
            <Download size={15} />
            导出分析
          </button>
        )}
      </Head>
      <div className="two">
        <form className="card padded stack" onSubmit={analyze}>
          <div className="row">
            <h2>对比数据</h2>
            {sample && <span className="tag">演示数据</span>}
            <button type="button" className="textlink right" onClick={reset}>
              清空数据
            </button>
          </div>
          <Field label="可加总指标">
            <Picker
              list={list}
              set={(k) => {
                pick(k);
                choose(all[k].dimensions![0]);
                reset();
              }}
              asset={a}
            />
          </Field>
          <div className="form">
            <Field label="分析维度">
              <select
                value={dim}
                onChange={(e) => {
                  choose(e.target.value);
                  reset();
                }}
              >
                {a.dimensions?.map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
            </Field>
            <Field label="对比周期">
              <input
                value={period}
                required
                onChange={(e) => {
                  title(e.target.value);
                  clear();
                }}
              />
            </Field>
          </div>
          <div className="observations">
            <div>
              <span>分组</span>
              <span>基期（{a.unit}）</span>
              <span>本期（{a.unit}）</span>
            </div>
            {rows.map((r, i) => (
              <div key={i}>
                {r.map((v, j) => (
                  <input
                    key={j}
                    required
                    aria-label={["分组", "基期", "本期"][j]}
                    type={j ? "number" : "text"}
                    step="any"
                    value={v}
                    onChange={(e) => {
                      values(
                        rows.map((z, l) =>
                          i === l
                            ? z.map((val, k) =>
                                k === j ? e.target.value : val,
                              )
                            : z,
                        ),
                      );
                      clear();
                    }}
                  />
                ))}
                <button
                  type="button"
                  className="plain"
                  disabled={rows.length === 1}
                  onClick={() => {
                    values(rows.filter((_, k) => k !== i));
                    clear();
                  }}
                >
                  <X size={14} />
                </button>
              </div>
            ))}
          </div>
          <button
            type="button"
            className="textlink"
            onClick={() => {
              values([...rows, ...blank()]);
              clear();
            }}
          >
            <Plus size={15} />
            添加分组
          </button>
          {!!links.length && (
            <>
              <b>因素观测值（可选）</b>
              <div className="observations">
                {links.map(({ src }) => (
                  <div key={src}>
                    <span>{all[src].name}</span>
                    {[0, 1].map((j) => (
                      <input
                        key={j}
                        type="number"
                        step="any"
                        placeholder={j ? "本期" : "基期"}
                        value={factors[src]?.[j] || ""}
                        onChange={(e) => {
                          const r = [...(factors[src] || ["", ""])];
                          r[j] = e.target.value;
                          observations({ ...factors, [src]: r });
                          clear();
                        }}
                      />
                    ))}
                  </div>
                ))}
              </div>
            </>
          )}
          {links.filter((e) => e.label === "计算因子").length === 2 && (
            <label className="check">
              <input
                type="checkbox"
                checked={product}
                onChange={(e) => {
                  mode(e.target.checked);
                  set(undefined);
                }}
              />
              校验两因子乘积并分解变化量
            </label>
          )}
          <button className="primary">
            <Play size={15} />
            开始分析
          </button>
        </form>
        <div className="card padded stack">
          <div className="row">
            <ChartSpline color="#3468ef" size={20} />
            <h2>变化贡献与规则</h2>
          </div>
          {!result ? (
            <Empty>按互斥分组填写两期数据，计算变化贡献并核对图谱规则</Empty>
          ) : (
            <>
              <div className="total">
                <small>
                  {a.name} · {period}
                </small>
                <strong>
                  {fmt(result.total.current)} {a.unit}
                </strong>
                <span>
                  变化 {fmt(result.total.delta)}　变化率{" "}
                  {pct(result.total.rate)}
                </span>
              </div>
              <h4>分组贡献</h4>
              {result.rows.map((r: any) => (
                <div key={r.segment}>
                  <div className="row">
                    {r.segment}
                    <b className="right">
                      {fmt(r.delta)} {a.unit}
                    </b>
                    <small>贡献 {pct(r.contribution)}</small>
                  </div>
                  <div className="bar">
                    <i
                      style={{
                        width:
                          (Math.abs(r.delta) /
                            (Math.abs(result.rows[0].delta) || 1)) *
                            100 +
                          "%",
                        background: r.delta < 0 ? "#f39351" : "#4481fe",
                      }}
                    />
                  </div>
                </div>
              ))}
              {result.decomposition && (
                <>
                  <h4>乘法分解</h4>
                  {result.decomposition.verified ? (
                    <>
                      {result.decomposition.effects.map((o: any) => (
                        <div className="row" key={o.code}>
                          {o.name}
                          <b className="right">
                            {fmt(o.effect)} {a.unit}
                          </b>
                        </div>
                      ))}
                      <small>
                        {result.decomposition.method} 舍入残差{" "}
                        {fmt(result.decomposition.residual)} {a.unit}。
                      </small>
                    </>
                  ) : (
                    <p className="notice warning">
                      {result.decomposition.reason}
                    </p>
                  )}
                </>
              )}
              {!!result.rules.length && <h4>图谱规则验证</h4>}
              {result.rules.map((r: any) => (
                <div key={r.code}>
                  <b>
                    {r.name}　{pct(r.rate)}
                  </b>
                  <span className={"pill " + (r.hit ? "warn" : "")}>
                    {r.hit == null
                      ? "待验证"
                      : r.hit
                        ? "达到阈值"
                        : "未达到阈值"}
                  </span>
                  <p>
                    {r.threshold != null
                      ? "波动阈值 " + r.threshold + "%。"
                      : ""}
                    {r.note}
                  </p>
                </div>
              ))}
              <small>{result.warning}</small>
            </>
          )}
        </div>
      </div>
    </>
  );
}
