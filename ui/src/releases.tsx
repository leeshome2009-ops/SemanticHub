import { useEffect, useState } from "react";
import {
  ArrowRight,
  ChevronRight,
  RefreshCw,
  ShieldCheck,
  Play,
} from "lucide-react";
import { api, useHub, Head, time, Field, Dialog, Code } from "./base";
import "./releases.css";

type Manifest = {
  metric: string;
  name: string;
  version: number;
  reason?: string;
  fingerprint: string;
  definition: string;
  formula: string;
  grain: string;
  unit: string;
  plan: {
    engine: string;
    origin: string;
    table: string;
    time_column: string;
    predicate?: { column: string; value: string };
  };
  dimensions: Record<string, { name: string; column: string; members: number }>;
};
type Spec = {
  metric: string;
  fingerprint: string;
  start: string;
  end_exclusive: string;
  expected: string;
  reference: string;
  audience: string[];
  max_days: number;
};
const states = {
  pending: "待复核",
  active: "生效中",
  superseded: "已替换",
  withdrawn: "已停用",
  rejected: "已退回",
};
const actions = {
  approve: "复核并生效",
  reject: "退回",
  withdraw: "立即停用",
  restore: "重新对账并申请回退",
};
type Action = keyof typeof actions;
type RecordItem = {
  id: string;
  status: keyof typeof states;
  valid: boolean;
  author: string;
  reviewer?: string;
  note?: string;
  withdrawal_note?: string;
  created: string;
  manifest: Manifest;
  spec: Spec;
  engine: string;
};
type Board = {
  configured: boolean;
  candidates: Manifest[];
  records: RecordItem[];
  events: {
    trace: string;
    action: string;
    at: string;
    actor: string;
    subject: string;
    metric: string;
    outcome: string;
    elapsed_ms: number;
    rows?: number;
  }[];
};
type Contract = {
  release: string;
  name: string;
  metric: string;
  max_days: number;
  unit: string;
  definition: string;
  engine: string;
  dimensions: Record<string, { name: string; allowed: string[] }>;
};
type Rows = {
  engine: string;
  trace: string;
  rows: { values: string[]; value: string | null }[];
  group_by: string[];
  scope: Record<string, string[]>;
};
const example = { start: "2025-03-03", end_exclusive: "2025-03-10" };
function Period({
  value,
  set,
}: {
  value: typeof example;
  set: (p: typeof example) => void;
}) {
  return (
    <div className="rel-split">
      {(["start", "end_exclusive"] as const).map((k) => (
        <Field
          key={k}
          label={k === "start" ? "起始日期（含）" : "结束日期（不含）"}
        >
          <input
            type="date"
            required
            value={value[k]}
            onChange={(e) => set({ ...value, [k]: e.target.value })}
          />
        </Field>
      ))}
    </div>
  );
}

export function QueryDialog({
  metric,
  release,
  hints = {},
}: {
  metric: string;
  release: string;
  hints?: Record<string, string>;
}) {
  const { data } = useHub();
  const [cap, load] = useState<Contract>(),
    [error, fail] = useState(""),
    [busy, start] = useState(false),
    [by, group] = useState<string[]>([]),
    [filters, filter] = useState(hints),
    [dates, setDates] = useState(
      data.demo && metric === "retail.paid"
        ? example
        : { start: "", end_exclusive: "" },
    ),
    [result, show] = useState<Rows>();
  useEffect(() => {
    api("agent/releases/" + encodeURIComponent(metric))
      .then((c: Contract) => {
        if (
          c.release !== release ||
          Object.entries(hints).some(
            ([k, v]) => !c.dimensions[k]?.allowed.includes(v),
          )
        )
          throw Error("发布版本或授权已变化，请关闭并重新获取上下文。");
        load(c);
      })
      .catch((e) => fail(e.message));
  }, [metric, release]);
  return (
    <Dialog wide title="确认语义查询">
      <div className="stack rel">
        {cap && (
          <>
            <div>
              <h2>{cap.name}</h2>
              <p>{cap.definition}</p>
              <small>
                {cap.engine} · {release} · 最多 {cap.max_days} 天
              </small>
            </div>
            <form
              className="stack"
              onChange={() => show(undefined)}
              onSubmit={async (e) => {
                e.preventDefault();
                start(true);
                fail("");
                show(undefined);
                try {
                  show(
                    await api("agent/query", {
                      metric,
                      release,
                      ...dates,
                      group_by: by,
                      filters: Object.fromEntries(
                        Object.entries(filters)
                          .filter(([, v]) => v)
                          .map(([k, v]) => [k, [v]]),
                      ),
                    }),
                  );
                } catch (e: any) {
                  fail(e.message);
                } finally {
                  start(false);
                }
              }}
            >
              <fieldset className="stack" disabled={busy}>
                {data.demo && metric === "retail.paid" && (
                  <small>
                    示例日期对应合成数据，问题中的相对日期须手动确认。
                  </small>
                )}
                <Period value={dates} set={setDates} />
                {Object.entries(cap.dimensions).map(([k, d]) => (
                  <div className="rel-dim" key={k}>
                    <label>
                      {d.name}
                      <select
                        aria-label={d.name}
                        value={filters[k] || ""}
                        onChange={(e) =>
                          filter({ ...filters, [k]: e.target.value })
                        }
                      >
                        <option value="">
                          全部授权成员（{d.allowed.length}）
                        </option>
                        {d.allowed.map((m) => (
                          <option key={m}>{m}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      <input
                        type="checkbox"
                        checked={by.includes(k)}
                        disabled={by.length >= 3 && !by.includes(k)}
                        onChange={(e) =>
                          group(
                            e.target.checked
                              ? [...by, k]
                              : by.filter((x) => x !== k),
                          )
                        }
                      />
                      按{d.name}分组
                    </label>
                  </div>
                ))}
                <small>
                  请核对日期和筛选条件。汇总和分组均按当前授权范围计算。
                </small>
                <button
                  className="primary"
                  type="submit"
                  disabled={!dates.start || dates.end_exclusive <= dates.start}
                >
                  <Play size={15} />
                  {busy ? "查询中…" : "执行查询"}
                </button>
              </fieldset>
            </form>
            {result && (
              <div className="rel-result">
                <div className="row">
                  <b>查询结果 · {result.rows.length} 行</b>
                  <small className="right">
                    {result.engine} · {result.trace}
                  </small>
                </div>
                <table>
                  <thead>
                    <tr>
                      {result.group_by.map((k) => (
                        <th key={k}>{cap.dimensions[k].name}</th>
                      ))}
                      <th>
                        {cap.name} {cap.unit}
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.rows.map((r, i) => (
                      <tr key={i}>
                        {r.values.map((v, j) => (
                          <td key={j}>{v}</td>
                        ))}
                        <td>{r.value ?? "无数据"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!result.rows.length && <p>当前范围无数据</p>}
              </div>
            )}
          </>
        )}
        {error && (
          <p role="alert" className="notice warning">
            {error}
          </p>
        )}
        {!cap && !error && <p>正在校验发布版本与成员权限…</p>}
      </div>
    </Dialog>
  );
}

function Definition({ d }: { d: Manifest }) {
  return (
    <div className="rel-definition">
      <p>{d.definition}</p>
      <Code
        text={
          d.formula +
          (d.plan.predicate
            ? " · " + d.plan.predicate.column + " = " + d.plan.predicate.value
            : "")
        }
      />
      <p>
        {d.plan.engine} · {d.plan.origin} / {d.plan.table} ·{" "}
        {d.plan.time_column}
      </p>
      <small>
        {d.grain} · {d.unit || "未指定单位"} · 口径指纹{" "}
        {d.fingerprint.slice(0, 12)}
      </small>
      <div className="tags">
        {Object.entries(d.dimensions).map(([key, v]) => (
          <span className="tag" key={key}>
            {v.name} · {v.column} · {v.members} 个成员
          </span>
        ))}
      </div>
    </div>
  );
}

function Proposal({
  d,
  refresh,
  disabled,
}: {
  d: Manifest;
  refresh: () => Promise<void>;
  disabled: boolean;
}) {
  const { data, toast } = useHub();
  const demo = data.demo && d.metric === "retail.paid";
  const [period, dates] = useState(
      demo ? example : { start: "", end_exclusive: "" },
    ),
    [ref, source] = useState(demo ? "合成零售日报" : ""),
    [expected, set] = useState(demo ? "180.00" : ""),
    [days, limit] = useState("31"),
    [audience, grant] = useState(
      demo ? ["admin", "agent", "viewer"] : ["admin"],
    ),
    [busy, start] = useState(false);
  if (d.reason) return <p className="notice warning">{d.reason}</p>;
  return (
    <form
      className="stack"
      onSubmit={async (e) => {
        e.preventDefault();
        start(true);
        try {
          await api("releases", {
            metric: d.metric,
            fingerprint: d.fingerprint,
            ...period,
            expected,
            reference: ref,
            audience,
            max_days: Number(days),
          });
          toast("对账通过，已提交复核");
          await refresh();
        } catch (e: any) {
          toast(e.message);
        } finally {
          start(false);
        }
      }}
    >
      <Definition d={d} />
      <h3>权威报表对账</h3>
      <Period value={period} set={dates} />
      <div className="rel-split">
        <Field label="报表或对账单编号">
          <input
            value={ref}
            required
            maxLength={100}
            onChange={(e) => source(e.target.value)}
          />
        </Field>
        <Field label={"授权字典全量值 · " + (d.unit || "原单位")}>
          <input
            value={expected}
            required
            inputMode="decimal"
            pattern="-?[0-9]+([.][0-9]+)?"
            onChange={(e) => set(e.target.value)}
          />
        </Field>
      </div>
      <h3>调用范围</h3>
      <div className="row">
        {data.roles.map((r) => (
          <label key={r.id}>
            <input
              type="checkbox"
              checked={audience.includes(r.id)}
              onChange={(e) =>
                grant(
                  e.target.checked
                    ? [...audience, r.id]
                    : audience.filter((x) => x !== r.id),
                )
              }
            />
            {r.name}
          </label>
        ))}
      </div>
      <Field label="单次查询最大天数（1–93）">
        <input
          type="number"
          min={1}
          max={93}
          required
          value={days}
          onChange={(e) => limit(e.target.value)}
        />
      </Field>
      <small>
        发布时将再次对账。角色、账号授权与维度成员权限会共同限制查询范围。
      </small>
      <button
        className="primary"
        disabled={
          disabled ||
          busy ||
          !audience.length ||
          !ref.trim() ||
          !period.start ||
          period.end_exclusive <= period.start
        }
      >
        <ShieldCheck size={16} />
        {busy ? "对账中…" : "对账并提交复核"}
      </button>
    </form>
  );
}

function Decision({
  row,
  action,
  refresh,
}: {
  row: RecordItem;
  action: Action;
  refresh: () => Promise<void>;
}) {
  const { close, toast } = useHub();
  const [note, write] = useState(""),
    [busy, start] = useState(false),
    [error, fail] = useState("");
  return (
    <Dialog title={actions[action]}>
      <div className="rel stack">
        <b>
          {row.manifest.name} · {row.id}
        </b>
        <Definition d={row.manifest} />
        <p>
          {row.spec.reference} · {row.spec.start} 至 {row.spec.end_exclusive}
          （不含） · {row.spec.expected} {row.manifest.unit}
        </p>
        <p>
          {row.spec.audience.join(" / ")} · 最多 {row.spec.max_days} 天
        </p>
        {action === "restore" ? (
          <p className="notice">
            按此版本原有的口径、权限和基准值重新对账。复核通过后会生成新版本。
          </p>
        ) : (
          <Field
            label={
              action === "withdraw"
                ? "停用后新的查询会被拒绝，请填写原因"
                : "复核意见"
            }
          >
            <textarea
              value={note}
              rows={3}
              maxLength={240}
              onChange={(e) => write(e.target.value)}
            />
          </Field>
        )}
        {error && (
          <p role="alert" className="warning">
            {error}
          </p>
        )}
        <button
          className="primary"
          disabled={busy || (action !== "restore" && !note.trim())}
          onClick={async () => {
            start(true);
            try {
              if (action === "restore")
                await api("releases", { ...row.spec, restore_of: row.id });
              else
                await api("releases/" + row.id, { action, note: note.trim() });
              close();
              toast(action === "restore" ? "已提交回退申请" : "发布状态已更新");
              await refresh();
            } catch (e: any) {
              fail(e.message);
            } finally {
              start(false);
            }
          }}
        >
          {busy ? "处理中…" : "确认" + actions[action]}
        </button>
      </div>
    </Dialog>
  );
}

export function Releases() {
  const { focus, go, data, dialog, toast } = useHub();
  const [board, load] = useState<Board>(),
    [error, fail] = useState("");
  async function refresh() {
    try {
      load(await api("releases"));
      fail("");
    } catch (e: any) {
      fail(e.message);
      toast(e.message);
    }
  }
  useEffect(() => {
    void refresh();
  }, []);
  const d =
    board?.candidates.find((x) => x.metric === focus) ||
    board?.candidates.find((x) => !x.reason) ||
    board?.candidates[0];
  const rows =
    board?.records.filter((x) => x.spec.metric === (focus || d?.metric)) || [];
  const pending = rows.some((x) => x.status === "pending");
  return (
    <>
      <Head>
        <button onClick={() => go("init")}>初始化资产</button>
        <button onClick={refresh}>
          <RefreshCw size={15} />
          刷新
        </button>
      </Head>
      {error && <p className="notice warning">{error}</p>}
      {board ? (
        <div className="rel stack">
          {!board.configured && (
            <div className="notice warning">
              未配置 Java
              查询服务。可查看发布条件，执行对账前请配置签名密钥和服务地址。
              {data.demo && " 本地演示可用 bash run_query_demo.sh 启动。"}
            </div>
          )}
          <div className="rel-grid">
            <section className="card padded stack">
              <div className="row">
                <h2>选择指标</h2>
                <small className="right">
                  {board.candidates.filter((x) => !x.reason).length} 项可对账
                </small>
              </div>
              {d ? (
                <>
                  <select
                    aria-label="待发布指标"
                    value={d.metric}
                    onChange={(e) => go("releases", e.target.value)}
                  >
                    {board.candidates.map((c) => (
                      <option key={c.metric} value={c.metric}>
                        {c.name} · {c.metric} · v{c.version}
                        {c.reason ? "（待完善）" : ""}
                      </option>
                    ))}
                  </select>
                  <Proposal
                    key={d.fingerprint || d.metric}
                    d={d}
                    refresh={refresh}
                    disabled={!board.configured || pending}
                  />
                  {pending && (
                    <small>已有待复核申请，处理完成后可再次提交。</small>
                  )}
                </>
              ) : (
                <p>初始化并审核指标后即可对账。</p>
              )}
            </section>
            <div className="stack">
              <section className="card padded stack">
                <div className="row">
                  <h2>发布记录</h2>
                  <small className="right">
                    {
                      board.records.filter(
                        (r) => r.status === "active" && r.valid,
                      ).length
                    }{" "}
                    项有效 ·{" "}
                    {board.records.filter((r) => r.status === "pending").length}{" "}
                    项待复核
                  </small>
                </div>
                {board.records.some(
                  (r) => r.status === "pending" && r.spec.metric !== d?.metric,
                ) && (
                  <div className="tags">
                    {board.records
                      .filter(
                        (r) =>
                          r.status === "pending" && r.spec.metric !== d?.metric,
                      )
                      .map((r) => (
                        <button
                          key={r.id}
                          onClick={() => go("releases", r.spec.metric)}
                        >
                          待复核 · {r.manifest.name}
                          <ChevronRight size={14} />
                        </button>
                      ))}
                  </div>
                )}
                {rows.length === 0 && (
                  <p className="hint">
                    此指标暂无发布记录。对账通过后，可在这里复核并启用查询。
                  </p>
                )}
                {rows.map((r) => {
                  const decide = (a: Action) => (
                    <button
                      className={a === "approve" ? "primary" : ""}
                      disabled={
                        a === "approve" &&
                        (!r.valid ||
                          !board.configured ||
                          (!data.demo && r.author === data.user))
                      }
                      onClick={() =>
                        dialog(
                          <Decision row={r} action={a} refresh={refresh} />,
                        )
                      }
                    >
                      {actions[a]}
                    </button>
                  );
                  return (
                    <article className="stack" key={r.id}>
                      <div className="row">
                        <b>
                          {r.manifest.name} · v{r.manifest.version}
                        </b>
                        <span className="right tag">{states[r.status]}</span>
                      </div>
                      <small>
                        {time(r.created)} · {r.author} · {r.engine}
                      </small>
                      <div>
                        {r.spec.reference} · {r.spec.expected} {r.manifest.unit}{" "}
                        · {r.spec.max_days} 天
                      </div>
                      <small>
                        {r.id} · {r.spec.audience.join(" / ")}
                      </small>
                      {r.note && (
                        <small>
                          {r.reviewer} · {r.note}
                        </small>
                      )}
                      {r.withdrawal_note && <small>{r.withdrawal_note}</small>}
                      {!r.valid && (
                        <small className="warning">
                          依赖发生变化，须重新对账。
                        </small>
                      )}
                      <div className="row">
                        {r.status === "pending" ? (
                          <>
                            {decide("approve")}
                            {decide("reject")}
                          </>
                        ) : r.status === "active" ? (
                          <>
                            {r.valid && r.spec.audience.includes("admin") && (
                              <button
                                className="primary"
                                onClick={() =>
                                  dialog(
                                    <QueryDialog
                                      metric={r.spec.metric}
                                      release={r.id}
                                    />,
                                  )
                                }
                              >
                                试查数据
                                <ArrowRight size={14} />
                              </button>
                            )}
                            {decide("withdraw")}
                          </>
                        ) : (
                          r.valid &&
                          ["superseded", "withdrawn"].includes(r.status) &&
                          !pending &&
                          decide("restore")
                        )}
                      </div>
                    </article>
                  );
                })}
              </section>
              <section className="card padded stack">
                <h2>最近执行</h2>
                {!board.events.length && (
                  <small>对账和查询会生成可追溯的记录。</small>
                )}
                <div className="rel-log">
                  {board.events.map((e) => (
                    <article key={e.trace}>
                      <div className="row">
                        <b>
                          {e.action} · {e.metric}
                        </b>
                        <span className="right">
                          {e.outcome === "ok" ? "成功" : e.outcome} ·{" "}
                          {e.elapsed_ms} ms
                        </span>
                      </div>
                      <small>
                        {time(e.at)} · {e.actor}
                        {e.subject !== e.actor ? " / " + e.subject : ""} ·{" "}
                        {e.trace}
                      </small>
                    </article>
                  ))}
                </div>
              </section>
            </div>
          </div>
        </div>
      ) : (
        !error && <p>正在加载发布记录…</p>
      )}
    </>
  );
}
