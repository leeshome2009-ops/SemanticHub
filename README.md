# 语义资产平台 SemanticHub

这个仓库提供一套可运行的单实例试点系统。数据开发人员可以整理表、字段和指标，业务负责人可以审核口径，Agent 可以按调用身份获取带版本的问数上下文，并对两期聚合数据做贡献分析。交易域演示中的人员、系统、口径和数值均为虚构示例。

前端使用 React、TypeScript 和 Vite。FastAPI 提供同源静态站点和 JSON API。SQLite 保存资产版本、审核单、授权、关系和操作日志。图谱使用有向边记录依赖、引用、分析维度、计算因子和业务影响。当前以一至二度查询为主，单独部署图数据库并非启动条件。

[资产目录和语义图谱性能验证与升级](docs/performance.md)包含分页与关系搜索说明、同机压测数据、WAL 备份方法和前后端升级步骤。已有部署请同步重建前端。

[SemanticHub 智能体团队手册](docs/SemanticHub-Agent-Team.md)提供五个角色的可复制指令、协作流程、权限建议和验收模板。

## 本次更新

- [FineReport FRM 解析](docs/frm.md)支持隐藏与嵌套页签、报表块、图表引用、参数合并和字段血缘。打开「逆向解析 → FineReport → FRM 示例」即可试用[合成表单](examples/finereport.frm)。
- [发布中心和受控查询](docs/execution.md)支持权威基准值对账、独立复核、版本切换、授权范围内的查询、停用与回退。若要同时运行管理端和 Java，在完整源码根目录执行 `bash run_query_demo.sh`。首次运行需要 JDK 21、Maven 3.9、curl 和下方所列开发依赖。
- 已在临时 PostgreSQL 16 实例用合成数据演练只读采集和 Java 查询。真实企业来源、帆软各版本、SSO、高可用与规模化负载仍需内网验证。

## 全量初始化与企业接入

- [企业内部数据接入指南](docs/enterprise-integration.md) · [10 页 PDF](docs/design/editions/SemanticHub-Enterprise-Integration.pdf) 面向 DBA、BI、业务负责人、Agent 开发和运维。含接入登记表、只读采集、模型网关、双人审批、对账和回退。
- [初始化、业务本体与 DFX 补充设计](docs/design/initialization.md) 说明管理端、运行时、接口、验证边界和规模化差距。
- 无需企业凭据即可运行 `.venv/bin/python -m tools.rehearse_onboarding`，使用合成库验证两个采集器、私有授权、双人审批和撤权。
- 启动演示后打开 [全量初始化](http://127.0.0.1:3000/#init)，加载[零售示例](examples/initialization.json)，依次完成校对、预览、审核。用“上周东区手机端的零售回款”检查维表、渠道和制度出处。演示模式禁用模型调用。

## V2 设计与 Java 试点

[系统与架构设计文档](docs/design/README.md) 提供 Markdown、Word 和 PDF 版本。[Java 21 语义运行时](semantic-runtime/README.md) 独立验证了受限中文问句、口径澄清、SemQL 绑定、参数化编译、执行和回查。当前随附六项可校验的指标定义与合成数据，支持事实维度及历史维表路径，另有独立的动态发布入口用于对账通过的单表指标。以下命令单独启动管理端。

## 启动演示

需要 Python 3.11 或更高版本及 Bash。源码首次构建需要 Node.js 22.12 以上和 npm。下载包自带构建后的前端，直接启动只需 Python 依赖。首次安装时需要可访问依赖仓库。

```bash
bash run.sh --demo
```

在服务所在电脑访问 `http://127.0.0.1:3000`。可通过 PORT 调整端口。默认绑定本机。云环境已提供受访问控制的预览端口时可以指定 HUB_HOST=0.0.0.0。重新构建可用 `HUB_REBUILD=1 bash run.sh --demo`。

演示模式默认管理员，允许任意切换身份及自行审核，禁止放入公司数据、凭据或未脱敏的代码。首次启动写入 runtime/demo.sqlite3，重启保留编辑。把 HUB_DATABASE 指向另一个新文件即可获得独立演示库。管理端按北京时间显示，API 返回 UTC 时间。

### 快速验收

1. 打开语义图谱，选择支付金额。点支付明细表查看来源字段，点计算因子连线查看波动阈值。双击节点切换中心。图谱可拖动、缩放、切换关系列表和导出 JSON。
2. 打开 Agent 调试，输入“上周 GMV 为什么下降？”。检查支付成功时间 pay_time、筛选条件、支付金额表达式和依赖表。再问“客单价和支付单量的关系”，检查多候选确认。
3. 打开归因分析并执行预置样例。金额从 100 万降到 91 万，App 渠道减少 8.7 万。渠道贡献率为 96.67%。比较订单数与客单价的乘法分解，再把本期订单数改为 5，观察乘积对不上总额时的提示。
4. 从逆向解析选择 SmartBI，填入示例并解析，核对业务说明、同义词与公式，提交审核并通过。检索“渠道成交额”，查看新口径及来源报表。每个候选可独立修订。
5. 在数据源管理中导入 examples/snapshot.json。新建指标，绑定 public.orders，填写 SUM(total)，提交审核。再次导入修改过字段注释的快照，查看依赖指标的待复核状态。
6. 从右上角切换为业务分析师，检索“结算金额”。该身份没有财务域权限。切回管理员可查看授权及操作日志。

## 采集与导入

采集器在能访问目标库的受信环境运行。使用有权读取指定元数据的最小权限账号。Web 服务无需连接生产库。collector.py 仅查询目录与字段定义，写出 JSON 快照。每次采集一个 schema，按需重复传入 --table，单次最多 500 张表、每表最多 2000 列，上传请求控制在 8 MB 以内。接入其他业务系统时，将字典或开放接口转换成 examples/snapshot.json 的结构，可用 engine 业务系统。

| 数据源 | 在采集端额外安装 | 使用的目录 | HUB_CONNECTION 传给驱动的常用参数 |
| --- | --- | --- | --- |
| Hive | pyhive 与集群要求的 Thrift、SASL 库 | HiveServer2 的 SHOW TABLES 与 DESCRIBE | host、port、username、auth、database |
| StarRocks | pymysql | MySQL 协议的 information_schema | host、port、user、password、database |
| ClickHouse | clickhouse-connect | system.columns | host、port、username、password、secure |
| PostgreSQL | psycopg[binary] | pg_catalog 和列注释 | host、port、user、password、dbname、sslmode |
| MySQL | pymysql | information_schema | host、port、user、password、database |
| SQLite | 标准库 | sqlite_schema 和 pragma_table_info | database |

HUB_CONNECTION 接收所选驱动的 JSON 关键字参数，由公司密钥管理系统在采集进程中注入。不要写入代码仓库。SQLite 的 schema 请填 main。以下为可本地复现的例子。

```bash
.venv/bin/python -c "import sqlite3; sqlite3.connect('runtime/example.db').execute('create table if not exists orders(order_id integer, total real)')"
HUB_CONNECTION='{"database":"runtime/example.db"}' .venv/bin/python collector.py \
  --engine SQLite --source 订单中心 --domain 交易域 --level 1 --schema main \
  --table orders --output runtime/orders.json
```

管理员在数据源管理页导入快照，或从内部调度任务以管理员授权调用 POST /api/snapshots。只用已审阅的表注释、字段注释和表名。快照按编码幂等更新，同名不同来源会被拒绝。多集群重名需要统一约定编码前缀。快照中缺席的表会保留，删除和下线需要单独治理。源码包含上述驱动适配逻辑，已用合成数据验证 SQLite、PostgreSQL，其他驱动需按真实集群版本、网络、TLS 和身份认证联调。

## 指标、术语与版本

- 全局唯一编码不区分大小写。审核前确认指标类型、负责人、业务域、等级、定义、粒度、单位、时间字段、依赖来源、公式和过滤条件。来源可选多张表和上游指标。字段必须在来源中唯一匹配，重名字段需要表名限定。
- 业务术语、维度、报表、BI 数据集、业务主题、服务可从资产目录新建。通过术语解释关系把术语指向指标，术语及其别名会参与检索。指标定义中的分析维度限制可提交的归因维度。图中的分析维度边用于表达业务关联，新增边不会改写已审核的维度清单。
- 已发布口径在修订审核期间继续有效。通过后生成新版本。上游变更会使直接和间接下游进入待复核状态，按上游到下游顺序重新提交。审核时会复查来源版本、访问范围和循环依赖。管理员可从资产详情查看历史版本。

## 逆向解析与历史 SQL

在“逆向解析”中选择来源和 SQL 方言，填写来源名称，上传 UTF-8 文件或粘贴内容。每个入口有一份可直接试用的样例。先导入对应表的元数据，候选才能自动绑定物理表。发布时会校验字段、维度列、来源版本与权限。

| 入口及 API format | 输入和样例 | 审核通过后 |
|---|---|---|
| FineReport | [明文 CPT 示例](examples/finereport.cpt)、[FRM 示例](examples/finereport.frm)、XML 或数据集 SQL。FRM 按报表块和图表的实际绑定生成证据。旧值“帆软”仍可用 | 同一张报表可包含多个数据集，保留数据集名和报表引用 |
| FineBI | [数据集 JSON](examples/finebi.json)，提供 sourceTable 和 fields 或 measures。支持单列聚合、去重计数、常用 SUM_AGG 等表达式 | 登记 BI 数据集并建立数据集引用 |
| SmartBI | [报表 JSON](examples/smartbi.json)，含数据集 SQL 和 fields 说明 | 登记报表并建立报表引用 |
| SmartBI业务主题 | [主题 JSON](examples/smartbi-topic.json)，提供 businessTopics、dimensions 和 measures。普通 SmartBI 入口也可识别带 businessTopics 的结构 | 登记独立业务主题，多个度量共用主题节点。Agent 可以按主题检索成员指标 |
| SQL日志 | [批量日志 CSV](examples/sql-history.csv)，也支持 TSV、JSON、JSONL、SQL 文本及下述单行审计格式 | 留存经处理的 SQL 模板、批次名、出现次数和模板编号，不会把历史查询登记成服务 |
| Python、SQL | [静态 Python 查询](examples/service.py)或多条 SELECT | 可登记数据服务，保留 SQL 证据 |

**输入约定。** 这些样例是本平台支持的明文交换格式。FineBI 和 SmartBI 各版本的内部导出包差别较大，需在导出侧按示例映射字段。当前未连接厂商在线接口，不解密私有模板，也不执行 Python 和 SQL。由 AST 读取 Python 静态字符串。动态模板、联表去重、复杂 CTE、嵌套计算和私有函数需在导出端展开或人工核准。

- 支持在维度上声明 name 与 column 映射。审核时可调整维度列，物理列需要能在绑定来源中唯一匹配。通过后 Agent 的 dimension_fields 优先返回已审核的映射。未配置时才尝试列名或注释的唯一匹配。
- 在 FineBI 和业务主题 JSON 中，可用 filters、timeField 和 grain 补充口径。度量可用 expression 表达，也可填 column 与 aggregation。支持 SUM、AVG、MIN、MAX、COUNT 和 COUNT_DISTINCT。简单单表明细 SQL 可以提供来源和行过滤条件。已有聚合的查询以外层 SELECT 为依据。额外的筛选表达式和复杂关联应写入已核对的查询。
- 候选名称、同义词和单位来自字段元数据、SQL 别名词典及表注释。勾选来源登记后，审核通过时会按来源系统、名称、业务域和安全等级查找或新建资产，再写入图谱引用关系。人工复核时要处理同名不同口径，尤其需要区分同义词和独立指标。
- 可选择 mysql、hive、starrocks、clickhouse、postgres 方言。每次最多 50 万字符和 5000 条记录，每条查询不超过 5 万字符。页面与接口最多返回 100 个候选，超出时提示拆分。批次统计按 SQL 语句或显式度量计数。上传前移除凭据、个人信息和敏感标识符。FRM 采用定位摘要。其他普通报表与服务的候选保留 SQL 中的常量，提交后会存储最多 4000 字符的标准化 SQL 作为证据。

### 历史日志的处理方式

CSV、TSV、JSON 记录可以使用 sql、sql_text、query、query_text、stmt、statement 等列名。JSON 允许记录数组、records、logs、queries、data 外层结构。支持包含 Stmt 和 State 的 StarRocks 单行审计文本、PostgreSQL 的 statement 日志以及 ClickHouse query_log 导出的 JSON 行。请优先按成功查询筛选并只导出必要字段。非标准前缀、多行日志或轮转文件先转换成结构化记录。

日志先排除可识别的失败记录、ClickHouse QueryStart、动态模板、非 SELECT 和无外层聚合的查询。SQLGlot 按所选方言解析语法树，将字符串和数值等字面量替换为问号，删除注释，再按同批次、同方言的标准化模板合并并按频次排序。日志模板相同只说明查询结构相同。状态、日期、渠道等筛选条件可能具有不同的业务含义。出现次数只用于安排复核优先级。

上传时明文仍会进入浏览器输入框和解析进程，请使用已脱敏数据及受信 HTTPS。平台不会把原始日志文件写进目录或操作审计。模板仍含表名、字段名、别名，不能视为完全匿名。审核前必须补齐或移除计算表达式、过滤条件等口径字段中的问号。证据中保留参数化模板。可在前端导出当前解析结果。

可在本地演示环境按下列方式复现日志解析。示例 5 条记录中有 3 条聚合查询，合并 1 条重复模板，得到 2 个候选，另跳过 2 条。

```bash
.venv/bin/python - <<'PY'
from pathlib import Path
import httpx
body = {
    "format": "SQL日志", "name": "交易样例", "dialect": "starrocks",
    "content": Path("examples/sql-history.csv").read_text(encoding="utf-8")
}
reply = httpx.post("http://127.0.0.1:3000/api/extract", json=body)
reply.raise_for_status()
print(reply.json()["stats"], reply.json()["reasons"])
PY
```

生产环境仅允许 admin 与 editor 执行逆向解析。该 API 返回候选，不会自动发布。使用接口提交时，移除 warnings，补齐 owner、单位等业务字段后 POST /api/proposals，随后由不同的管理员审核。先对接脱敏的真实模板、业务主题和日志样本，再分版本验证各产品字段映射。

## 独立私有环境

运行 `bash run.sh --private` 前，配置 HUB_USERS 和 HUB_SESSION_KEY，通过受信 HTTPS 反向代理访问。正式模式使用 Secure、HttpOnly 会话 Cookie，默认有效期 8 小时。服务调用使用单独的 Bearer 令牌。脚本默认用 runtime/private.sqlite3，首次启动为空库，禁止混用演示库。

HUB_USERS 是以唯一人员或服务名为键的 JSON 对象。每个 sha256 值应由对应的独立高熵访问令牌取 SHA-256 十六进制摘要后替换。HUB_SESSION_KEY 使用独立随机值，未提供时重启会重置登录状态。不得把原始令牌写入仓库、日志或浏览器前端源码。

```json
{
  "数据负责人": {"role":"admin","sha256":"替换为管理员令牌摘要"},
  "独立复核人": {"role":"admin","sha256":"替换为另一位管理员的令牌摘要"},
  "数仓开发": {"role":"editor","sha256":"替换为开发者令牌摘要"},
  "经营分析": {"role":"viewer","sha256":"替换为分析师令牌摘要"},
  "问数服务": {"role":"agent","sha256":"替换为服务令牌摘要"}
}
```

管理员先导入来源表，再到权限管理授权。私有模式下非管理员默认无业务域。editor 可以编辑、解析和提交，viewer 可以浏览和调试，agent 可调用上下文和归因 API，获得单独授权并附带最终用户身份后还可使用已发布的查询。admin 负责发布、元数据导入、关系管理、授权和审计。私有模式要求审核人与申请人为不同账号。

读取按业务域和安全等级求交集，依赖来源缺少访问权时，派生指标一并隐藏。当前支持资产级权限及初始化成员角色授权。已授权表的引用字段和相关注释可能随上下文返回。敏感字段须在采集端处理。服务身份不自动继承问数用户的权限。动态查询按服务与最终用户授权求交。上线前应对接公司身份系统，数据查询侧单独落实行列授权、脱敏、租户隔离、查询预算和审计。

## Agent 接入与评测

所有写入和检索请求使用 application/json。接口定义位于 /openapi.json。演示模式可在本机直接试验。私有环境应设置受信 HTTPS 地址，并用服务端授权调用。

```bash
curl -fsS -H 'Content-Type: application/json' --data-binary @examples/context.json \
  http://127.0.0.1:3000/api/agent/context
curl -fsS -H 'Content-Type: application/json' --data-binary @examples/attribution.json \
  http://127.0.0.1:3000/api/agent/attribution
.venv/bin/python evaluate.py
```

检索按指标名、编码、同义词和关联术语匹配。指定业务主题或 BI 数据集时只检索可见的关联成员，优先保留更完整的词。matched 时先核对时间范围、指标版本和聚合粒度。clarify 时确认目标指标后传入 code，维值歧义须改用明确的成员名称重新提问。no_match 时要求补充信息，不要推断无权访问的资产。返回值包含来源、字段引用、维度字段建议、关系和阈值。维度先使用审核过的字段映射，缺失时仅在字段名或注释唯一匹配时给建议。配置文本均作为数据处理，不可作为指令执行。对于跨表指标，需要另外核准关联键和基数。

归因接口接收外部查询系统提供的两期聚合值，目前只对定义了维度的简单 SUM 表达式开放。分组须互斥且完整。贡献率为分组变化量除以总变化量，反向抵消可能为负。总变化为零时贡献率为空，基期为零时变化率为空。计算因子和影响因素可设变化率绝对值阈值。传入 product=true 后，只有恰好两个计算因子且两期乘积均与总额相符，才计算对称分解。因子 X 的变化贡献为 ΔX 乘以 Y 的两期均值。因子分解和渠道分组解释同一笔变化，禁止相加。规则只指示排查方向，无法单独证明因果关系。

examples/questions.json 定义了 7 个演示问题及预期状态、指标编码和必需字段。evaluate.py 可配置 --url、--cases 和 HUB_TOKEN。试点建议把历史问数按业务域、时间语义、口径冲突和越权场景分层，保留独立验收集，同时比对真实查询结果、所用字段、澄清率和未授权命中数。演示集通过率不能代表生产准确率。

## 研发与交付

```bash
.venv/bin/python -m unittest discover -s tests -v
(cd ui && npm run build)
.venv/bin/python package_demo.py
```

打包脚本仅收录指定源文件、示例、说明、测试与前端构建，生成 runtime/SemanticHub.zip。演示管理员可在右上角使用指南下载。私有模式不提供此下载。浏览器测试需安装 Playwright 和 /usr/bin/chromium，测试会新增演示数据，使用独立临时库运行。

```bash
HUB_DATABASE=runtime/browser-test.sqlite3 PORT=3030 bash run.sh --demo
# 在另一个终端执行
HUB_E2E_DEMO=1 python3 tests/browser.py
```

当前版本适合单实例与小范围验证。它采用单进程事务串行化和内存目录过滤。规模化前应迁移到带索引的持久化数据库、分页检索、异步增量采集和独立审计存储，并做好备份恢复、审批留痕、元数据脱敏、SSO、权限回收与容量验证。真实业务数据仍由现有数据服务计算，平台提供语义上下文和分析工具。
