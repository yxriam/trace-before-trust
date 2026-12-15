# 数据库、LLM 网关、工具调用 Agent + MCP、LLM 评审与回归门禁规格

- 日期：2026-11-27，Pacific/Auckland；1.0
- 需求来源：用户 2026-11-27 选定四项：LLM 网关 + 调用追踪、工具调用 Agent + MCP、LLM 评审 + 回归门禁、数据库；要求设计好、讲解细（另写讲解文档）。
- 基线：`refactor/module-layout` 工作区（大量未提交改动，含同日的 [骗局知识库 RAG](scam-knowledge-rag.md)）。

## 目标与边界

目标：把项目里分散的模型调用、检索数据和评测结果收进一个可查询的数据库；所有模型调用经过一个有追踪、重试、降级、缓存和排队的网关；在此之上做一个工具调用 Agent，并用 MCP 协议对外提供同一组工具；用经过校准的 LLM 评审给分析结果的有据性打分，指标下降时 CI 失败。

约束（沿用现有安全边界）：
- **隐私分级**：调用标 `personal`（含采集资料）只能走本机回环模型；`public`（公开语料、场景类别）才可走 Azure。网关强制执行，不靠调用方自觉。
- 新增依赖只有官方 `mcp` SDK（MCP 服务需要）；数据库用 Python 自带的 sqlite3（FTS5），其余用标准库。
- 提示词仍只在 `collector/eval/prompts.json`。
- Agent 的工具全部只读；不调用 GPU 生成、不发消息、不访问外网。

非目标：不换掉 8002 的账号分析主链路（只给它加追踪）；不做 Agent 的前端界面；不把 Postgres/pgvector 装到用户电脑（表结构保持可迁移，写明）；不在 CI 里跑需要模型的评测（CI 只跑确定性部分）。

## 模块与文件

| 模块 | 文件 | 要点 |
|---|---|---|
| 数据库 | `collector/store.py` | `logs/app.db`，WAL；`PRAGMA user_version` 迁移；表：`llm_calls`、`llm_cache`、`kb_chunks` + `kb_fts`（FTS5）、`eval_metrics`、`agent_runs`、`agent_steps` |
| 知识库迁移 | `collector/scam_kb.py` | 入库写 `kb_chunks`/`kb_fts`；关键词检索改用 FTS5 `bm25()`；向量以 float32 BLOB 存库；接口不变 |
| LLM 网关 | `collector/llm_gateway.py` | `chat()`：隐私路由、超时、指数退避重试（只对超时/429/5xx）、提供方降级、temperature=0 请求缓存、本机 GPU 单并发排队、按价格表记成本、trace/span 写 `llm_calls`；`traced()` 给不走 chat 的调用（8002 账号分析）记追踪 |
| 接入 | `collector/warning_card.py`、`collector/account_llm.py` | 示意稿改写改走 `chat(privacy='personal')`；8002 调用外包 `traced()`，行为不变 |
| Agent 工具 | `collector/agent_tools.py` | 工具注册表：名称、说明、JSON Schema、隐私级别；`list_scenarios`、`get_evidence`、`search_cases`；参数按 Schema 校验 |
| Agent | `collector/agent.py` | 受 JSON Schema 约束的“行动”输出（工具名枚举）；最多 6 步；最终答案引用的证据必须是本次取回过的，否则修复一次，仍不合格则退回规则版；每步写 `agent_steps` |
| MCP | `collector/mcp_server.py` | 官方 SDK（FastMCP，stdio）暴露同一组工具；附 Claude Desktop 配置示例 |
| 评审 | `collector/eval/judge.py`、`collector/eval/data/judge_calibration.json` | 逐句判定“是否被所引证据支持”；先在人工标注集上测评审与标签的一致率，再给真实分析打有据率 |
| 门禁 | `collector/eval/gate.py`、`collector/eval/baseline.json`、`.github/workflows/ci.yml` | 读最新指标与基线比较，超出允许下降即退出码 1；CI 跑确定性的 BM25 检索评测 + 门禁 |
| ROI | `collector/roi_report.py` | 增加“网关追踪”一节（按功能的调用数、缓存命中、重试、p50 延迟、成本） |

## 验收

| 编号 | 条件 | 证据 |
|---|---|---|
| DB01 | 新库自动建表；旧版本库按 user_version 升级；并发写不报锁（WAL） | 程序测试 |
| DB02 | 知识库迁到数据库后，检索评测与 JSON 版对比并记录差异 | eval 输出 |
| GW01 | `personal` 请求不会发往非回环地址（即使配置了 Azure） | 程序测试 |
| GW02 | 超时/5xx 重试并成功；4xx 不重试；主提供方失败时 `public` 请求降级到下一个 | 程序测试（假 HTTP） |
| GW03 | 相同 temperature=0 请求第二次命中缓存，不再调模型；每次调用一行追踪 | 程序测试 + 实跑 |
| AG01 | Agent 只能调用注册表里的工具，参数不合 Schema 时报错回给模型而不执行 | 程序测试（脚本化假模型） |
| AG02 | 到步数上限停止；最终答案引用了未取回的证据时修复或退回规则版 | 程序测试 |
| AG03 | 用本机 Qwen 在两个展示账号上实跑，保存每步追踪 | 实跑 |
| AG04 | 每条计划必须引用其场景所依赖的那类发现的证据（如 family_emergency 必须引用写明亲属关系的那条），只引用照片、生日等附带细节时退回修复并告诉模型缺哪几个编号；`list_scenarios` 按发现给出各自的证据编号（仍只有编号、没有原文）（2026-12-15） | 程序测试 + 实跑 |
| MCP01 | MCP 客户端能列出并调用工具 | 装 SDK 后的实测 |
| JD01 | 评审在标注集上的一致率写入数据库 | 实跑 |
| JD02 | 门禁：指标低于基线时退出码 1；CI 跑 BM25 检索门禁 | 程序测试 + CI 配置 |
| JD03 | 评审先过稳定性检查再给 Agent 打分（2026-11-28 用户要求）：同一模型、同一套提示词、不走缓存、打乱顺序，把同一批陈述各判 3 次；每条陈述单独一次调用。全部一致且只有一个模型才报告有据率，否则只报告“评审不稳定”和哪几条变了 | 程序测试 + 实跑 |
| JD04 | 评审在一批没有参与提示词调参的留出样本（`judge_holdout.json`，24 条，正反各半）上单独计分，写入 `judge_holdout`；对外只引用留出集的数字 | 程序测试 + 实跑 |

## 停止条件

以上程序测试全部通过、实跑项写明结果即停；需要模型的实跑若本机模型无法启动，记为“未实测”，不伪造。
