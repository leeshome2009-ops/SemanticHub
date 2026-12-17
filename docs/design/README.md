# SemanticHub 公司级语义资产管理平台设计

> 本轮增补 · [FRM 表单解析与验收](../frm.md) · [发布中心与 Java 受控查询架构](../execution.md)。下文独立的 /v2 演示协议与动态发布接口分别部署。

> **最新实现补充**　[全量初始化、业务本体与 DFX](initialization.md) · [企业内部数据接入指南](../enterprise-integration.md) · [10 页 PDF](editions/SemanticHub-Enterprise-Integration.pdf)。下方原评审稿及 Word、PDF 版保留早期基线，当前接口与测试以增补说明和源码为准。

两份文档面向同一套 V2 方案。PDF 适合评审，Word 便于批注，Markdown 便于跟踪修订。参考材料包括项目方提供的腾讯 DataBuddy 方案整理稿、仓库 v1.1 实现与[隔离评审](../production-readiness.md)。没有核验微信文章原文，其中提及的准确率不代表本项目表现。

| 文档 | 主要内容 | 在线阅读 | 评审版 | 编辑版 |
| --- | --- | --- | --- | --- |
| 系统设计 | 业务口径、三类 Agent、数据接入、认证、SemQL、授权、根因分析、验收用例 | [Markdown](system-design.md) | [PDF](editions/SemanticHub-System-Design.pdf) | [Word](editions/SemanticHub-System-Design.docx) |
| 架构设计 | 组件分层、Java 选型、存储、调用时序、编译、部署、容量与迁移 | [Markdown](architecture.md) | [PDF](editions/SemanticHub-Architecture.pdf) | [Word](editions/SemanticHub-Architecture.docx) |

## 先验证问数链路

[Java 运行时及复现命令](../../semantic-runtime/README.md) 提供 6 个合成指标与 2 种访问范围。建议先读系统设计第 10 至 11 节，再看架构设计第 03、09 节。前者区分业务示意和当前协议，后者描述实现与演进。

## 评审材料

- [九张可独立查看的架构和流程图](figures/)
- [合成交易与退款的独立对账 SQL](../verification/trade.sql)
- [现有平台的调用延迟与语义探针记录](../verification/)
- [语义契约前期设计](../semantic-contract.md)

图、表和指标中的业务样例均为演示用。生产阶段需要真实数据、身份、数据水位和容量验证。现有平台、Java 试点和目标方案的区别在两份文档中均有说明。
