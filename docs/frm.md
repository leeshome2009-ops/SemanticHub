# FineReport 表单逆向解析

适用于可授权导出的明文 XML 表单。入口为「逆向解析 → FineReport → FRM 示例」。点击「开始解析」后依次查看数据集与参数、字段血缘、组件绑定和告警。选择候选进入编辑器，确认来源表、时间列、粒度、单位、固定过滤条件和密级后再提审。勾选登记来源时，审批会建立报表引用关系。

[示例模板](../examples/finereport.frm)与[自动化测试](../tests/test_frm.py)使用虚构数据。示例是结构测试夹具，未在帆软设计器中验证导入或渲染。解析器没有加载厂商 Java 类、执行表单公式和 SQL，也没有调用大模型。

## 从一个数追溯到来源

| 在示例中观察到的事实 | 可用于治理的证据 |
| --- | --- |
| 默认显示「渠道明细」，另有「均值分析」 | 2 个页签、3 个组件，两个组件同名，保留各自的路径和 ID |
| 支付概览 B2 引用 payments.amount | 原始行列序号均为 1，B1 提供别名「支付总金额」，分组器和函数支持 SUM |
| C2 列出同一字段的明细，图表再次引用 B2 | 字段只登记一次，保留各个位置和用法。图表沿用 B2 的汇总方式 |
| 隐藏页的系列使用 AverageFunction | 单独生成「平均支付金额」，与 SUM 分别保留证据和别名 |
| 数据集将 pay_amount 投影为 amount | 两项候选公式分别为 `SUM(pay_amount)` 与 `AVG(pay_amount)`。未关联目录时要补绑表 |
| archived 已声明，未观察到绑定 | 待核查插件与运行时引用，不据此删除 |
| month 在表单、控件和数据集各出现一次 | 合并为一个参数，保留三处来源、类型和范围标志 |

## 接口与证据格式

`POST /api/extract` 接收 UTF-8 JSON，须有管理员或数据开发权限。演示环境本机可用以下命令重放。企业模式使用 HTTPS、独立凭据和经过脱敏的输入。

```bash
.venv/bin/python - <<'PY'
from pathlib import Path
import httpx
payload = {"format":"FineReport", "name":"渠道支付分析.frm", "dialect":"mysql",
           "content":Path("examples/finereport.frm").read_text(encoding="utf-8")}
r = httpx.post("http://127.0.0.1:3000/api/extract", json=payload)
r.raise_for_status()
f = r.json()["form"]
print(f["status"], len(f["tabs"]), len(f["components"]), len(f["bindings"]))
print([(m["column"], m["function"], m["aliases"]) for m in f["metric_terms"]])
PY
```

结果含 `candidates`、`stats`、`skipped`、`reasons` 和 `form`。后者独立保留解析证据。只有明细的合法表单也可以导出 JSON。`OK` 表示本次扫描未发现已知告警，`PARTIAL` 提示存在需核实的片段，`UNSUPPORTED` 表示没有可识别的组件或参数。状态无法证明业务口径正确。

| 字段 | 说明 |
| --- | --- |
| parser、sha256 | 解析版本与提交文本的 UTF-8 摘要。候选来源包含前 16 位和定位摘要 |
| tabs、components | 容器路径、零基页签序号、静态标题、默认选中状态、控件 ID、类型和嵌套路径。未选中页在界面标作隐藏，不代表运行时可见性规则 |
| datasets、parameters | 声明和观察标志、参数定义与来源。参数类型冲突产生告警，保留各来源类型 |
| bindings | 单次使用，包括组件路径、坐标或系列、列、函数、原始类型和别名。图表回查另带 source_block |
| fields | 按数据集和列汇集用法、函数、别名，bindings 指向绑定数组的零基下标。仅有列号时保留 ordinal |
| metric_terms | 按数据集、列和函数组织的汇总线索，分别保留绑定下标。可提取时 candidate 关联编辑器草稿 |
| warnings、warning_count | 告警代码、定位和简短说明，最多输出前 200 条并记录总数 |

## 识别规则与人工复核

- 解析 Form、FormBook、带命名空间的表单和旧 Container。兼容直接标签及 Widget、InnerWidget 的 class 类型。逐层枚举 WCardLayout 中的所有卡片，标题数量不一致时逐一保留卡片序号。WTitleLayout 按标题区和正文区配对。动态标题不求值，未知控件记录类型和位置。
- 读取报表块中的 DSColumn。SummaryGrouper 表示汇总，缺失函数保持未定。MonoGrouper 表示明细，CustomGrouper 表示分组，FunctionGrouper 读取 divideMode。未知类型不推断求和。表头先向上再向左最多各找 12 格，遇到数据格或公式停止。过滤跨列横幅和常见合计词。复杂合并表头和父格依赖需在设计器里核对。
- 支持 MoreNameCDDefinition 和 OneValueCDDefinition 的常见直接列绑定。ReportDataDefinition 只在所属报表块或同一页签内明确且唯一指定的报表块回查，范围取两个端点。跨 Sheet、运算式、重复坐标和没有定位依据的引用均不猜测。其他插件定义进入告警。
- SQLGlot 解析单表投影。仅当列映射明确且无查询级筛选、聚合、分页、去重等改变数据范围的操作时，才从报表汇总生成候选。部分上游聚合或筛选可保留字段及子句类型，标记 review，禁止二次汇总。宏、复杂关联、公式和未知函数由负责人补充。模板级过滤、动态脚本、币种、业务日期和组织权限均需另行确认。
- 表单证据不会返回完整数据集 SQL、连接属性和参数默认值。显示名、字段、控件名与静态文本仍可能涉及业务敏感内容，上传前应在内网移除敏感内容。原文件不入库，解析记录仅含操作人、来源名、数量等。编辑器提审会保存所选候选的证据摘要，完整 JSON 由操作者按企业保留策略保存。
- 单份输入最多 50 万字符，XML 禁止 DTD 和外部实体。FRM 最多 2 万个节点、深度 80、组件 1500、绑定 3000，候选最多展示 100 条。超限应在导出侧按报表或业务域拆分。

## 内网验收

准备实际设计器与服务器的版本、插件清单和脱敏样本。每个版本至少包含多层隐藏页签、无标题正文、同名组件、同列不同聚合、参数冲突、图表引用、动态筛选和只有明细的表单。逐份记录设计器中可见的页签路径、组件、坐标、字段、口径和对应权威结果。对比字段召回、错误绑定、重复候选、未解析告警和同口径对账差异。存在跨块错绑、权限字段遗漏或无依据的汇总时暂停该类型上线。

加密、二进制、外置资源或依赖运行时插件的模板应由企业在授权的帆软环境解码并导出可读结构。当前未接入 FormIO、设计器或服务器，不能据合成夹具推断贵司真实版本的覆盖率。后续可在内网增加厂商适配器，复用这里的结构化证据、审批和发布流程。
