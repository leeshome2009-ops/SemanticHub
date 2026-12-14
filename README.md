# 语义资产平台 SemanticHub

这个仓库提供一套可运行的单实例试点系统。数据开发人员可以整理表、字段和指标，业务负责人可以审核口径，Agent 可以按调用身份获取带版本的问数上下文，并对两期聚合数据做贡献分析。交易域演示中的人员、系统、口径和数值均为虚构示例。

前端使用 React、TypeScript 和 Vite。FastAPI 提供同源静态站点和 JSON API。SQLite 保存资产版本、审核单、授权、关系和操作日志。图谱使用有向边记录依赖、引用、分析维度、计算因子和业务影响。当前以一至二度查询为主，单独部署图数据库并非启动条件。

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

管理员在数据源管理页导入快照，或从内部调度任务以管理员授权调用 POST /api/snapshots。只用已审阅的表注释、字段注释和表名。快照按编码幂等更新，同名不同来源会被拒绝。多集群重名需要统一约定编码前缀。快照中缺席的表会保留，删除和下线需要单独治理。源码包含上述驱动适配逻辑，实际运行已验证 SQLite，其他驱动需按真实集群版本、网络、TLS 和身份认证联调。

## 指标、术语与版本

- 全局唯一编码不区分大小写。审核前确认指标类型、负责人、业务域、等级、定义、粒度、单位、时间字段、依赖来源、公式和过滤条件。来源可选多张表和上游指标。字段必须在来源中唯一匹配，重名字段需要表名限定。
- 业务术语、维度、报表、服务可从资产目录新建。通过术语解释关系把术语指向指标，术语及其别名会参与检索。指标定义中的分析维度限制可提交的归因维度。图中的分析维度边用于表达业务关联，新增边不会改写已审核的维度清单。
- 已发布口径在修订审核期间继续有效。通过后生成新版本。上游变更会使直接和间接下游进入待复核状态，按上游到下游顺序重新提交。审核时会复查来源版本、访问范围和循环依赖。管理员可从资产详情查看历史版本。
- 帆软类 XML 示例见 examples/finereport.xml，能识别 Query、SQL 等节点中的明文查询。SmartBI 类 JSON 示例见 examples/smartbi.json，可读 sql、query 等字段及 fields 中的列说明。也可以直接粘贴报表数据集的 SQL。不同产品版本、加密模板、私有表达式和在线 API 需按部署做适配。
- Python 使用 AST 读取静态字符串。SQLGlot 按 MySQL 兼容语法分析外层 SELECT 聚合列、WHERE 和 GROUP BY。动态模板、复杂 CTE、联表去重、窗口函数及方言差异均需人工复核。候选名称、同义词和单位来自报表字段、别名词典及表注释，不能替代业务审核。提交时会保存最多 4000 字符的标准化 SQL 作为证据，导入前必须移除敏感字面值。
- 平台不执行上传的脚本和 SQL。勾选来源登记后，审核发布会同步登记相同等级和业务域的报表或服务，并添加引用边。

## 独立私有环境

运行 `bash run.sh --private` 前，配置 HUB_USERS 和 HUB_SESSION_KEY，通过受信 HTTPS 反向代理访问。正式模式使用 Secure、HttpOnly 会话 Cookie，默认有效期 8 小时。服务调用使用单独的 Bearer 令牌。脚本默认用 runtime/private.sqlite3，首次启动为空库，禁止混用演示库。

HUB_USERS 是以唯一人员或服务名为键的 JSON 对象。每个 sha256 值应由对应的独立高熵访问令牌取 SHA-256 十六进制摘要后替换。HUB_SESSION_KEY 使用独立随机值，未提供时重启会重置登录状态。不得把原始令牌写入仓库、日志或浏览器前端源码。

```json
{
  "数据负责人": {"role":"admin","sha256":"替换为管理员令牌摘要"},
  "数仓开发": {"role":"editor","sha256":"替换为开发者令牌摘要"},
  "经营分析": {"role":"viewer","sha256":"替换为分析师令牌摘要"},
  "问数服务": {"role":"agent","sha256":"替换为服务令牌摘要"}
}
```

管理员先导入来源表，再到权限管理授权。私有模式下非管理员默认无业务域。editor 可以编辑、解析和提交，viewer 可以浏览和调试，agent 只能调用上下文和归因 API。admin 负责发布、元数据导入、关系管理、授权和审计。私有模式要求审核人与申请人为不同账号。

读取按业务域和安全等级求交集，依赖来源缺少访问权时，派生指标一并隐藏。当前是资产级权限。已授权表的字段名称和注释可能随上下文返回。敏感字段须在采集端处理。服务身份不自动继承问数用户的权限。上线前应对接公司身份系统并做最终用户与服务权限求交，数据查询侧单独落实行列授权、脱敏、租户隔离、查询预算和审计。

## Agent 接入与评测

所有写入和检索请求使用 application/json。接口定义位于 /openapi.json。演示模式可在本机直接试验。私有环境应设置受信 HTTPS 地址，并用服务端授权调用。

```bash
curl -fsS -H 'Content-Type: application/json' --data-binary @examples/context.json \
  http://127.0.0.1:3000/api/agent/context
curl -fsS -H 'Content-Type: application/json' --data-binary @examples/attribution.json \
  http://127.0.0.1:3000/api/agent/attribution
.venv/bin/python evaluate.py
```

检索按指标名、编码、同义词和关联术语匹配，优先保留更完整的词。matched 时先核对时间范围、指标版本和聚合粒度。clarify 时展示可选口径，请用户确认后传入 code。no_match 时要求补充信息，不要推断无权访问的资产。返回值包含来源、字段引用、维度字段建议、关系和阈值。维度与字段名或注释唯一匹配时才给建议。配置文本均作为数据处理，不可作为指令执行。对于跨表指标，需要另外核准关联键和基数。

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
