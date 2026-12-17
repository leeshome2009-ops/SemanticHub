# SemanticHub Java 语义运行时

这个模块实现了一条可在本地验证的 V2 查询路径。Java 21 与 Spring Boot 提供 HTTP 接口，Spring JDBC 执行受限 SQL。内置 H2 数据来自[合成交易样本](../docs/verification/trade.sql)，没有接入企业库。试点不依赖在线大模型，也不会自动执行 V1 新增的指标。

[系统设计第 11 节](../docs/design/system-design.md#11-java-试点的实际调用契约) 描述当前协议。[架构设计](../docs/design/architecture.md) 第 03、09 节说明语言选择与编译规则。

## 管理端动态发布

从仓库根目录执行 `bash run_query_demo.sh` 启动双服务演示，或按[企业接入与查询协议](../docs/execution.md)部署内部签名入口。私有模式禁用 /v2 演示令牌，使用独立的 JDBC 来源清单。对账、审批和查询接口由管理端统一暴露。下文 /v2 示例仍使用独立的合成交易目录。

## 版本化业务语义

[trade.json](src/main/resources/trade.json) 是合成发布 trade-r18 的定义文件。设置 HUB_V2_CATALOG 可在启动时读取本地审阅文件。增加可执行算子和维度关系仍需服务端实现。发布时校验别名、指标版本、算子单位、引用依据及维度白名单。操作摘要包含版本和定义指纹。新增接口及样例见[增补设计](../docs/design/initialization.md)。

- `GET /v2/ontology?metric=trade.paid_amount@2.0.0` 查看业务对象、适用关系、口径规则和可请求操作。
- `POST /v2/dimensions` 以单一 group_by 和时间范围枚举授权成员，不传 filters。
- `POST /v2/bind` 支持按 trade.channel 与 trade.region 分组和用 filters 限定标准编码，例如 `{"trade.region":["EAST"]}`。语义绑定成功后返回 context，包含知识来源、适用关系和相关成员。invalid_mapping、unresolved_member、cardinality_limit 均不可继续执行。

## 构建和独立验证

在本目录使用 JDK 21 和 Maven 3.9。以下命令使用 Bash。

```bash
mvn clean package
```

构建会运行 17 项测试。若已经安装仓库根目录的 Python 依赖，可从仓库根目录执行下列对账。脚本在临时端口启动 Java，使用一次性令牌通过 HTTP 请求数据，将结果与 SQLite 参考 SQL 比对，打印一份响应与调用轨迹，最后关闭服务。

```bash
.venv/bin/python -m tools.verify_runtime
```

## 手工启动与调用

在 semantic-runtime 目录下启动。仅允许本地合成数据测试。默认监听 127.0.0.1 的 8081 端口。未开启演示模式、主令牌不合格或两枚令牌相同，启动会失败。令牌由启动者生成并通过环境传入，不写入仓库。

```bash
export HUB_V2_DEMO=true
export HUB_V2_TOKEN="$(openssl rand -hex 32)"
export HUB_V2_APP_TOKEN="$(openssl rand -hex 32)"
java -jar target/semantic-runtime-2.0.0-SNAPSHOT.jar &
runtime_pid=$!
```

等到终端出现 Started RuntimeApp，在同一终端执行。主令牌可查看合成的 App 与 Web，第二枚可选令牌仅允许 App。下例使用 Python 标准库作为 HTTP 客户端，Java 运行时本身不需要 Python。

```bash
python3 - <<'PY'
import json, os, urllib.request, uuid

def call(path, body=None, key=None):
    headers = {"Authorization": "Bearer " + os.environ["HUB_V2_TOKEN"],
               "Content-Type": "application/json"}
    if key:
        headers["Idempotency-Key"] = key
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request("http://127.0.0.1:8081/v2/" + path, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as response:
        return json.load(response)

print(call("metrics")["scope"])
question = call("resolve", {"question": "上周扣除退款的 GMV 是多少？"})
print(question["prompt"])
# 这个固定示例明确选择按退款发生期计算。业务应用需等待用户选择。
intent = call("confirm", {"confirmation_ref": question["confirmation_ref"], "choice": "flow"})
plan = call("plans", {"intent_ref": intent["intent_ref"]})
print(plan["semql"])
result = call("runs", {"plan_ref": plan["plan_ref"]}, str(uuid.uuid4()))
print(result["rows"])
print(call("traces/" + result["trace_id"]))
PY
```

结束演示时，在启动服务的同一终端运行 `kill "$runtime_pid"`，然后清除临时环境变量。内存数据会随进程结束而清空。

## 可执行语义范围

| 输入 | 当前行为 |
| --- | --- |
| GMV 是什么意思 | 只返回定义 |
| 上周 GMV | 全渠道 160.00 元 |
| 上周按渠道看 GMV | App 100.00 元，Web 60.00 元 |
| 上周按大区看 GMV | 华东 EAST 100.00 元，华南 SOUTH 60.00 元 |
| 上周东区手机端的 GMV | 按支付当时的门店归属和渠道筛选，100.00 元 |
| 上周沿海区 GMV | 多义别名，要求用明确成员重问 |
| 上周扣除退款的 GMV 是多少 | 要求确认。flow 得 125.00 元，App 身份得 70.00 元。cohort 暂不支持 |
| 上周支付人数 | 跨渠道去重，1 人 |
| 上周按设备型号看 GMV | unsupported，无执行引用 |

“上周”演示锚点固定为 2025 年 3 月 11 日，查询期间为 3 月 3 日零点至 10 日零点，起点含、终点不含。演示水位为 3 月 11 日零点，源时间按上海本地日历处理。

通过 `GET /v2/metrics` 获得允许的指标版本、别名、分组和数据范围。除少量中文规则外，可直接 `POST /v2/bind` 提交结构化 SemQL，然后使用返回的 intent_ref 请求计划。

```json
{
  "metric": "trade.paid_amount@2.0.0",
  "start": "2025-03-03",
  "end_exclusive": "2025-03-10",
  "group_by": ["trade.channel"]
}
```

业务状态为 `definition_ready`、`needs_clarification`、`no_match`、`unsupported`、`invalid_semql` 或 `data_not_ready` 时，不能执行查询。只有 `intent_bound` 可请求计划，只有 `plan_ready` 可提交执行。执行为同步方式，结果位于 rows。以 `GET /v2/runs/{result_ref}` 回查。引用限同一身份使用，签发后 15 分钟失效。重试应在引用有效期内使用同一个幂等键。相同键关联不同计划返回 409。

## 生产边界

- 未提供通用 SQL、任意表关联、未审核的表达式、外部数据库访问或不受限的自由文本问数。金额为定点数，净额分别聚合后相减，支付人数与订单数精确去重。
- 仅两个演示身份。策略固定在服务端，执行查询会向支付和退款两端分别绑定允许的渠道。没有企业 SSO、在线策略撤回、真实租户隔离或可持久化的审计系统。
- 轨迹保存账户、阶段、版本、语义参数和摘要。当前只记录正常业务路径，记录最多保留约一天，重启即清空。失败请求的完整审计、异步任务、限流、动态发布及多引擎适配仍需实施。
- V1 Python 平台继续承担资产目录、BI 逆向与已有审批。Java 试点使用启动时读取的独立发布。企业上线前需要将两者经签认的发布清单对接，进行同口径对账并完成授权和恢复演练。
