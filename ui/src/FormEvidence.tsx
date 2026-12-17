import { useState } from "react";
type Part = {
  path: string;
  id: string;
  title?: string;
  type: string;
  tabs: { title?: string; index: number; selected: boolean }[];
};
export type FormReport = {
  status: "OK" | "PARTIAL" | "UNSUPPORTED";
  components: Part[];
  tabs: unknown[];
  fields: {
    dataset: string;
    column: string;
    ordinal: string;
    lineage?: {
      column: string;
      table: string;
      aggregate?: string;
      clauses?: string[];
      review?: boolean;
    };
    usages: string[];
    functions: string[];
  }[];
  parameters: {
    name: string;
    sources: unknown[];
    multi: boolean;
    range: boolean;
  }[];
  datasets: { name: string; declared: boolean; observed: boolean }[];
  bindings: {
    component: string;
    dataset: string;
    column: string;
    ordinal?: string;
    cell?: string;
    location?: string;
    alias: string;
    usage: string;
    function: string;
    origin: string;
  }[];
  warning_count: number;
  warnings: { code: string; path: string; detail: string }[];
};
const labels: Record<string, string> = {
  DATASET_SQL_REVIEW: "数据集有汇总或筛选，需复核 SQL",
  TAB_COUNT_MISMATCH: "标题与卡片数量不一致",
  UNKNOWN_GROUPER: "分组方式未知",
  CHART_REF_UNRESOLVED: "图表引用无法定位",
  UNKNOWN_FUNCTION: "未知聚合函数",
  MISSING_FUNCTION: "未提供聚合函数",
  LINEAGE_REVIEW: "需核实来源与计算方式",
  UNKNOWN_WIDGET: "暂未适配控件",
  ORDINAL_COLUMN: "待核实字段序号",
  DYNAMIC_TITLE: "动态标题未求值",
  FORMULA_REVIEW: "公式需人工核实",
  UNDECLARED_DATASET: "未声明数据集",
  UNSUPPORTED_DEFINITION: "暂未适配图表",
  EMPTY_LAYOUT: "空布局",
  NO_SUPPORTED_COMPONENTS: "未找到可识别的组件",
  SOURCE_COLUMN_MISMATCH: "来源表缺少对应列",
};
export function FormEvidence({ form: f }: { form: FormReport }) {
  const [path, select] = useState("");
  const describe = (p: Part) =>
    [
      ...p.tabs.map(
        (t) =>
          (t.title || "页签 " + (t.index + 1)) + (t.selected ? "" : "（隐藏）"),
      ),
      p.title,
      p.id,
    ]
      .filter(Boolean)
      .join(" / ");
  const blocks = new Map(f.components.map((p) => [p.path, describe(p)]));
  const rows = f.bindings.filter((b) => !path || b.component === path);
  return (
    <div className="frm-evidence stack">
      <div className="row">
        <b>FRM 解析证据</b>
        <span className="right tag">
          {
            { OK: "已解析", PARTIAL: "部分解析", UNSUPPORTED: "未支持" }[
              f.status
            ]
          }
        </span>
      </div>
      <small>
        {f.tabs.length} 个页签 · {f.components.length} 个组件 ·{" "}
        {f.fields.length} 个字段 · {f.bindings.length} 处绑定
      </small>
      <details>
        <summary>
          数据集 {f.datasets.length} · 参数 {f.parameters.length}
        </summary>
        {f.datasets.map((d) => (
          <p key={d.name}>
            {d.name} ·{" "}
            {!d.declared
              ? "未声明"
              : d.observed
                ? "观察到引用"
                : "未观察到引用"}
          </p>
        ))}
        {f.parameters.map((d) => (
          <p key={d.name}>
            参数 {d.name} · {d.sources.length} 处来源 {d.multi ? "· 多选" : ""}{" "}
            {d.range ? "· 范围" : ""}
          </p>
        ))}
      </details>
      <details>
        <summary>字段血缘与汇总方式</summary>
        <div>
          {f.fields.map((v, i) => (
            <p key={i}>
              <b>
                {v.dataset}.{v.column || "#" + v.ordinal}
              </b>{" "}
              · {v.usages.join(" / ")} {v.functions.join(" / ")}
              <br />
              <small>
                {v.lineage
                  ? [
                      v.lineage.table + "." + v.lineage.column,
                      v.lineage.aggregate,
                      v.lineage.clauses?.join(", "),
                      v.lineage.review ? "需核对数据集 SQL" : "",
                    ]
                      .filter(Boolean)
                      .join(" · ")
                  : "来源待核实"}
              </small>
            </p>
          ))}
        </div>
      </details>
      <details>
        <summary>查看组件和字段绑定</summary>
        <select
          aria-label="按组件查看"
          value={path}
          onChange={(e) => select(e.target.value)}
        >
          <option value="">全部组件</option>
          {f.components.map((p) => (
            <option key={p.path} value={p.path}>
              {describe(p)}
            </option>
          ))}
        </select>
        <div>
          {rows.map((b, i) => (
            <p key={i}>
              <small>
                {blocks.get(b.component)} · {b.location} {b.cell}{" "}
                {b.origin === "CHART_RESOLVED" ? "（引用）" : ""}
              </small>
              <br />
              {b.dataset}.{b.column || "#" + b.ordinal} ·{" "}
              {b.function || b.usage} {b.alias}
            </p>
          ))}
          {!rows.length && <p>未观察到字段绑定</p>}
        </div>
      </details>
      {!!f.warning_count && (
        <details className="warning">
          <summary>
            待核实 {f.warning_count} 项
            {f.warning_count > 200 ? "（显示前 200 项）" : ""}
          </summary>
          <div>
            {f.warnings.map((w, i) => (
              <p key={i}>
                {labels[w.code] || w.code} · {blocks.get(w.path) || w.path}{" "}
                {w.detail}
              </p>
            ))}
          </div>
        </details>
      )}
      {!f.bindings.length || !f.bindings.some((b) => b.usage === "SUMMARY") ? (
        <small>未找到汇总绑定，仍可导出解析证据。</small>
      ) : null}
    </div>
  );
}
