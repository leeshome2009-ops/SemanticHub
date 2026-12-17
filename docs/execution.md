# 指标发布中心与 Java 受控查询

**适用范围**　单实例、隔离数据、只读试点。管理端维护定义、成员字典、业务依据和授权。Java 21 服务负责校验执行计划、生成参数化 SQL 并访问预先批准的来源。模型只能提交业务编码、版本、时间、维度和筛选值。旧版 `/v2/*` 合成样例保留独立配置，动态发布通过 `/api/agent/*` 使用。

## 本地验证

从完整源码根目录执行 `bash run_query_demo.sh`。需要 JDK 21、Maven 3.9、Python 3.11+、curl 和项目所需 Node.js。脚本在 JAR 缺失时构建，生成临时签名密钥，启动本机 Java 和管理端。修改源码后先执行 `(cd semantic-runtime && mvn clean package)` 和 `(cd ui && npm run build)`。演示库默认在 `runtime/query-demo.sqlite3`，不应含任何真实数据。仅使用目录或逆向解析时仍可运行 `bash run.sh --demo`。

1. 访问本机 3000 端口的「全量初始化」。加载零售示例，使用规则继续，预览、提交并审核。进入「发布中心」选择零售实收金额 retail.paid。
2. 核对 2025-03-03 至 2025-03-10（不含）的合成日报全量值 180.00。先填 179，确认对账失败。改为 180，提交复核并生效。演示允许自行审批，私有环境要求不同管理员。
3. 在试查中查看总额 180，按经营大区分组得到 EAST 120、SOUTH 60。3 月 10 日的 40 元排除在外。切到「Agent 调试」，问“东区手机端的零售回款”，确认时间和筛选后得到 100 元。默认日期只为演示，问题中的时间表达需要人工确认。
4. 停用后用原发布 ID 请求应失败。从旧记录申请回退，重新对账和复核会生成新 ID。修改指标或任何相关依赖后，旧口径不能直接回退，应按新定义重提。

## 发布的内容与状态

`GET /api/releases` 返回管理员可见的发布条件、所有当前生效及待复核申请、最近 200 条记录与最近 50 条执行事件。没有配置 Java 服务时仍可查看口径准备情况。configured 仅表示桥接参数齐备，实际连通性由对账验证。

| 阶段 | 入口与检查 |
| --- | --- |
| 选择口径 | 每项包含定义、版本、物理计划、成员摘要、业务依据、依赖版本与 SHA-256 指纹。来源表、时间列和版本均来自目录 |
| 提交 | `POST /api/releases`，提交 metric、fingerprint、start、end_exclusive、expected 十进制字符串、reference、audience、max_days。按已登记字典的完整范围对账，结果为空或不等时阻止申请 |
| 复核 | `POST /api/releases/{id}`，传 action 为 approve 或 reject 以及 note。批准前重新执行对账，核对来源摘要、SQL 模板摘要和依赖版本 |
| 切换 | 同一个指标至多一条 pending、一条 active。切换检查原生效版本与代数，在同一事务内将原版本改为 superseded 并更新生效指针 |
| 撤销与回退 | withdraw 立即停用，不等待执行器。回退重用已停用或已替换记录的原始申请参数并附 restore_of。依赖不同、审批期间记录变化或重复处理会被拒绝 |

目前只接受一张事实表或经过审核的单表视图。支持 SUM(数值列)、COUNT(列)、COUNT(DISTINCT 列)、可选单列字符串等值条件。每个可筛选维度都要绑定事实列和有限成员字典。维表用于采集编码、标签和别名。运行时按事实键筛选，复杂跨表、慢变维和多事实关系应在受控视图中先完成验证。FRM 可提取 AVG 等候选，执行层仍会独立判断是否支持。

## 运行时架构

```mermaid
sequenceDiagram
    participant A as Agent 或业务页面
    participant C as 管理端
    participant M as 版本目录
    participant J as Java 执行器
    participant D as 只读数据源
    A->>C: 获取已审核定义与可执行版本
    C->>M: 检查依赖、成员摘要与身份交集
    C-->>A: 版本、口径、允许的维度与成员
    A->>C: 提交版本、日期与结构化筛选
    C->>M: 重查当前授权和发布指针
    C->>J: 带签名和一次性随机数的执行计划
    J->>J: 核验签名、有效期、来源、字段与预算
    J->>D: 使用参数化语句查询
    D-->>J: 分组及十进制结果
    J-->>C: 签名结果、来源摘要和 SQL 摘要
    C->>M: 再次核验版本、身份和权限，记录审计
    C-->>A: 通过则返回结果，否则丢弃
```

管理端在等待 Java 时释放目录事务。执行器只接收内部 `POST /internal/semantic`，不应暴露给浏览器或模型。请求、响应分别使用不同前缀的 HMAC-SHA256 验签。请求有效期 30 秒，最多容许发送方快 3 秒，单进程缓存已消费的随机数。跨实例或重启场景需共享重放保护、统一授时和密钥轮换。

## 企业接入

1. 按[企业内部数据接入指南](enterprise-integration.md)在隔离环境导入快照和成员字典。先使用受控视图排除不可见行列。由 DBA 核对业务日期时区、字符集、大小写、精度、空值、重复键及数据水位。对账只覆盖字典中登记的编码，字典缺失会漏数，应与独立 SQL 比较总额及每个分组。
2. 复制[来源配置](../examples/execution-sources.json)至部署目录。origin、engine、表名和字段必须与快照一致。dimensions 必须与发布计划的维度列集合完全一致，所有列都参与行约束。predicates 限定可选的等值口径，强制租户隔离或强制过滤还应在数据库实现。from、until 是可用的左闭右开窗口。映射、水位或连接变化后调整 revision 并重新对账。
3. Java 设置 `HUB_V2_DEMO=false`、`HUB_V2_SOURCES` 为上述文件路径，移除演示用的 `HUB_V2_TOKEN` 和 `HUB_V2_APP_TOKEN`。以 connection 为 RETAIL 为例，从密钥系统注入 `HUB_JDBC_RETAIL_URL`、`HUB_JDBC_RETAIL_USER` 和 `HUB_JDBC_RETAIL_PASSWORD`。PostgreSQL 使用 jdbc:postgresql://，MySQL 和 StarRocks 采用 jdbc:mysql://，企业环境启用服务端证书与主机名校验。禁止在 URL 中拼入口令。用仅有指定视图 SELECT 权限的独立账号。JDBC 连接池还会设置只读标志。
4. 两个进程共享独立随机 `HUB_BRIDGE_KEY`，允许 43 至 128 位 URL 安全字符，可用密钥系统生成 32 字节以上随机量。管理端设置 `HUB_BRIDGE_URL`，同机示例为 `http://127.0.0.1:8081`。跨主机需使用受信 HTTPS 根地址，独立网关仅对管理端放行，禁止记录请求体和身份头。启动 `java -jar semantic-runtime/target/semantic-runtime-2.0.0-SNAPSHOT.jar` 以及 `bash run.sh --private`。
5. 配置 `HUB_USERS` 时为每个需查数的人员和服务增加 queries。以下是字段示意，令牌摘要按 README 生成，禁止提交真实凭据。两位执行对账的管理员都需要对应指标的完整授权。普通调用先按角色、域、等级、依赖和成员角色检查，再叠加账号范围。没有指标键则拒绝查数，空对象表示不额外收窄已有角色权限，空列表表示无可用成员。改变环境变量后重启管理端。

```json
{
  "owner": {"role":"admin","sha256":"替换为唯一摘要","queries":{"retail.paid":{}}},
  "reviewer": {"role":"admin","sha256":"替换为另一摘要","queries":{"retail.paid":{}}},
  "analyst": {"role":"viewer","sha256":"替换为用户摘要","queries":{"retail.paid":{"retail.channel":["APP"]}}},
  "assistant": {"role":"agent","sha256":"替换为服务摘要","queries":{"retail.paid":{"retail.channel":["APP","WEB"]}}}
}
```

## Agent 请求

私有模式下服务使用 `Authorization: Bearer <服务令牌>`，同时由可信后端在 `X-Hub-Subject` 中附带已验证业务用户的独立令牌，支持 viewer 或 editor。两个主体都要在发布受众中。身份头不进入模型上下文。该方案适用于受控联调，正式部署应替换为短时委托令牌和企业身份网关。

1. `POST /api/agent/context` 发送 `{"question":"东区手机端的零售回款"}`。先处理歧义。execution 为空时仅可解释口径。matched 不等于执行授权。
2. `GET /api/agent/releases/retail.paid` 返回当前 release、定义、单次天数上限和用户实际可用的成员编码。按需选取，不把完整成员清单无差别提交给模型。
3. `POST /api/agent/query` 提交以下结构。release 必须替换为上一步取得的 ID。返回 rows 中的 values 与 group_by 顺序一致，value 使用十进制字符串或 null。响应还包含单位、授权范围、指纹、执行引擎和 trace。包含额外 SQL 或未知字段会被拒绝。

```json
{
  "metric":"retail.paid",
  "release":"替换为当前发布ID",
  "start":"2025-03-03",
  "end_exclusive":"2025-03-10",
  "group_by":["retail.region"],
  "filters":{"retail.channel":["APP"],"retail.region":["EAST"]}
}
```

## 运行限制与故障处置

- 单次查询最多 93 天、8 个授权维度、3 个分组、每个过滤维度最多 20 个值。每个授权字典最多 500 个值。返回超过 100 行直接拒绝。即使 group_by 为空，也会为所有受控维度绑定成员范围。
- Java 并发上限 8，每个来源连接池最多 3 条，语句超时 7 秒。管理端等待预算 14 秒，签名报文上限 256000 字节。拒绝未批准来源、列和固定条件。403 检查双方授权及来源，409 复查生效指针、依赖或基准数，422 核对时间与结构，429 降低并发，502 至 504 排查服务、密钥、时钟及数据源。超时不返回部分结果。
- 发布中心记录操作者、最终主体、版本、耗时、返回行数和请求、结果、SQL 及来源的摘要。基准值及审批意见会入库，应按敏感资产保护目录。上线前补齐外部防篡改审计、日志保留、限流、灾备和租户隔离。目录仍使用 SQLite，升级到结构版本 3 前请先备份一致性快照，降级时配套恢复旧版本数据。
- 从项目根目录执行 `.venv/bin/python -m tools.verify_release` 做 H2 联调。真实 PostgreSQL 的隔离演练需安装 psycopg 3、可执行的 initdb 和 pg_ctl，以普通用户设置 PG_BINDIR 指向 PostgreSQL bin 目录后运行 `.venv/bin/python -m tools.verify_release --postgres`。脚本临时创建本机集群和随机凭据，不读取已有公司连接，完成后关闭服务。
- H2 与 PostgreSQL 16 的演练使用合成数据，含只读采集、全量对账、版本切换、角色与成员限制、停用与回退。MySQL 和 StarRocks 通过编译层测试，尚缺实库验证。Hive 和 ClickHouse 的现有采集能力不代表已支持动态执行。尚未完成企业 SSO、生产压测、多实例高可用或真实业务报表验收。
