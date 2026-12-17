# P2 灵境工作台 · 项目证据地图

> 状态：部分现行（证据基线 2026-12-13，HEAD `1d313d7`；数据规模沿用 2026-11-20 扫描；2026-12-16 变化见 §5–§6；2026-12-17 模型选型/退避、出题 Agent、题库建表方案与真实面试路线见 §7）
>
> 生成时间：2026-12-13｜仓库 `C:\SiteYeb`｜分支 `main`｜HEAD `1d313d7`
> 执行模式：`interview`（只读业务代码，只更新面试材料与文档）
> 目标岗位：中小企业 AI Agent 工程师 / FDE

## 0. 基线

| 项 | 事实 |
|---|---|
| 产品线 | P2 7.2，一个仓库四种形态：Media / Transcribe / Lite / Lite Demo |
| 技术栈 | React 19 + Vite + Tailwind / FastAPI / PostgreSQL 17 + pgvector / Redis 7 + RQ / LangGraph / Langfuse |
| 规模 | 34 个 ORM 模型 + 1 张 pgvector Core 表；21 个路由组；18 个受治理 Agent 工具 |
| 数据基线 | 2026-11-20 扫描（历史）：videos 14,380；content_chunks 98,271（向量覆盖 100%）；subtitle_segments 5,667,374；有字幕视频 14,160 |
| 最新回归 | 2026-12-13：后端 pytest 134 passed / 1 deselected；前端 55 文件 / 428 用例；真实后端 E2E 1 passed；Media/Lite `/health` 200 |
| 部署 | Docker Compose；Media `80`/`12302`，Transcribe `127.0.0.1:12703`，Lite `12305`/`12705` |
| 工作树 | 本轮只更新 `docs/interview/`；业务代码存在切分支前就有的未提交改动，未触碰 |

## 1. 20 分钟五问

| # | 问题 | 一句话回答 | 主要证据 | 状态 |
|---|---|---|---|---|
| 1 | 请求从哪进？ | 浏览器打 Nginx 同源 `/api`，FastAPI 路由层先过 CSRF 校验与 JWT 会话，再进入业务路由；对话入口是 `POST /api/assistant/chat/stream`（SSE）。 | `backend/app/main.py:286`（include_router）、`backend/app/main.py:280`（CSRF）、`backend/app/auth.py:214`（get_current_user）、`backend/app/routers/assistant.py:260` | 已验证（代码 + 单测） |
| 2 | 数据从哪来、写到哪？ | 视频与字幕由 worker 用 ffmpeg/Faster-Whisper 落 PostgreSQL；98,271 个语义块带 halfvec 向量进 HNSW；Redis 只放队列、缓存、限流与任务状态。 | `backend/app/tables.py`（content_chunks / halfvec）、`backend/app/migrations.py:221`（向量版本索引）、`backend/app/migrations.py:232`（pg_trgm GIN）、`backend/app/services/rq_client.py:71` | 已验证（代码 + 文档基线） |
| 3 | LLM 在哪被调？ | 统一走 `services/llm.py` 的 provider 封装；Agent 侧由 `chat_agent` 组装 LangGraph ReAct；主站/Lite 支持本地 Qwen4 与外部 DeepSeek 双通道、四种策略与快捷选型；检索侧 embedding / cross-encoder reranker 走 SiliconFlow（`services/embeddings.py`、`services/rerank_client.py`）。 | `backend/app/services/llm.py`（ProviderRuntime / fallback_order / call_with_fallback）、`backend/app/agents/chat_agent.py`（_invoke_with_fallback）、`backend/app/services/hybrid_search.py`（embedding）、`backend/app/services/rerank_client.py` | 已验证（代码 + 双 LLM 报告 + 12-17 检索校验） |
| 4 | 失败怎么处理？ | 四层：工具层（预算/超时/重试/熔断）、模型层（通道级错误分类 + 退避 + 换 provider + SSE 不重放）、任务层（RQ 超时 + 启动恢复 + 30s 对账）、交互层（HITL 确认 + 跨进程兜底）。 | `backend/app/agents/tool_runtime.py`、`backend/app/services/llm.py`、`backend/app/worker.py`、`backend/app/agents/chat_agent.py` | 已验证（单测 + 代码 + 真实兜底） |
| 5 | 结果怎么被验？ | 前端 55 文件 / 428 用例、后端 134 passed / 1 deselected、真实后端 E2E 1 passed；检索质量用 27 条固定集与 8 条人工集，但只在 2.94/SQLite 时代跑过，7.2/pgvector 未复测。 | 本次实测命令见 `04-test-and-evaluation.md`；`docs/eval/p2_retrieval_eval.py`、`docs/eval/P2-2.94-summary.json` | 部分验证（缺口见 §4） |

## 2. 六大主题证据索引

### Business Goal｜解决什么问题

- 目标用户：个人 / 家庭 / 小团队，在可信局域网里自建学习工作台，不想把视频、笔记、待办、日程散在四五个 SaaS 里。
- 痛点：本地视频课有字幕但没有结构；收藏夹不产生学习路径；通用聊天助手不知道你的视频库和进度。
- 可量化结果：14,380 个视频、5,667,374 条字幕、98,271 个语义块进入同一检索面；一条学习路径的每一步都绑定真实存在的视频（`backend/app/models.py:477`，`learning_path_steps.video_ids`）。
- **没有**真实客户、付费转化或 ROI 数据；这是个人项目，不能编商业指标。

### Architecture｜整体架构

- 入口：Nginx 静态站点 + `/api` 同源反代；Lite 是同一代码库的裁剪 profile，不是分叉。
- 应用：FastAPI 单体，路由按域拆 19 组；Agent 编排在进程内，SSE 直出。
- 数据：PostgreSQL 17 同时承载 OLTP 与向量（pgvector `halfvec` + HNSW），Redis 承载队列/缓存/限流。
- 异步：RQ `ai_jobs` / `summary_jobs` / `background` 三条队列，worker 复用后端镜像。
- 关键取舍：转写做成**独立控制面**而非第二套数据面（ADR-001，`docs/releases/2026-11-20-p2-7.2-media-split.md:54`）。

### Core Capabilities｜核心能力

| 能力 | 实现 | 证据 |
|---|---|---|
| 三路混合检索 | 词法 pg_trgm + 向量 HNSW + 元数据通道，RRF 融合（K=60，权重 0.8/1.2/1.5），再 cross-encoder 重排 | `services/hybrid_search.py:38,436,591` |
| 受治理工具调用 | 18 个 ToolSpec，工具预算、单工具上限、写操作上限 1、超时、重试、熔断 | `agents/tool_registry.py:46`、`agents/tool_runtime.py:61` |
| 双 LLM 兜底 | 本地 Qwen4 / 外部 DeepSeek，四条策略；每通道独立超时/重试/退避/提示；SDK 不重试 | `services/llm.py`、`assistant_runtime_settings` |
| 意图→能力包 | 10 个完整 profile 能力包，意图决定本轮工具集，不把全部工具塞给模型 | `agents/skills.py:39` |
| 写操作 HITL | LangGraph `interrupt` 出确认卡；许可由 post-model hook 发放、工具侧消费，10 分钟过期 | `agents/chat_agent.py:404`、`agents/write_guard.py:37` |
| 撤回 | 每次写入落 `agent_actions`，状态 `applied` 可撤回为 `undone` | `services/agent_actions.py:151` |
| 四层记忆 | 原始消息 / 会话摘要 / 长期记忆 / 用户档案 KV | `services/memory.py:230,264,377,434` |
| 配置资产版本库 | 7 个文本资产，Git 语义（commit/branch/tag/merge/rollback/publish/audit）落在 PG | `services/asset_registry.py`、`models.py:730` 起 8 张表 |
| MCP | JSON-RPC 子集（initialize / tools/list / tools/call / ping），按 profile 过滤工具 | `routers/mcp.py:49`、`mcp/registry.py:352` |

### Data Flow｜数据流

抓取/导入 → 扫描入库（子目录扫描不误删，ADR-003）→ 转写（Faster-Whisper / whisper.cpp）→ 语义分块（约 565 字/块）→ embedding → `content_chunks`（带 `vector_version`）→ 查询改写 + 同义扩展 → 三路并行召回 → RRF → 重排 → 拼上下文 → LLM 生成 → SSE 流式返回 → AgentRun/AgentAction 审计。

可信边界：模型只看到检索片段与画像摘要；工具参数经 schema 校验；写操作必须人工确认；Transcribe 控制面用 `X-Ops-Token` 且只绑回环。

### Engineering｜工程保障

- 超时与重试：工具 `timeout_s` / `max_retries` / `breaker_failures`；LLM 只对 network/429/5xx 重试，401/403/404 直接换 provider（`services/llm.py:69`）。
- 双 LLM：本地 Qwen4 / 外部 DeepSeek，`local_first / external_first / local_only / external_only`；每通道独立超时、尝试、退避、no reasoning、提示；SDK `max_retries=0`，只由业务层重试。
- 并发与成本：provider 级节流（local 串行、external 最小间隔 0.3s）、每日对话额度、登录/注册限流（`services/rate_limit.py:59`）、工具总预算。
- 幂等与恢复：RQ `compute_job_timeout`；worker 启动恢复（requeue interrupted / sync DB queue / stale tasks）+ 30s 对账（`worker.py:105,139`）。
- 观测：`request_id` contextvar、JSON 日志、日志脱敏 `redact()`（`core/observability.py:39,85`）；Langfuse v4 `chat_scope` / `job_scope` / `retrieval.hybrid`，fail-open。
- Trace 边界：同进程内可继承；worker 是独立根 trace，靠 `job_id` 关联，没有 W3C `traceparent` 跨进程传播。
- 前端：SSE 用 `fetch + ReadableStream` 手写解析（EventSource 不支持 POST），中断后续跑同一 `run_id`。

### Evaluation｜有效性证明

- 检索：2.94 时代 27 条固定集，hit@6 = 18/27（66.7%），MRR 0.3963，P50 1753ms；块检索切换时 8 条人工集从 25% → 100%。
- 重排：LLM listwise 约 5000ms → cross-encoder 484ms，且分数可当阈值。
- 回归：前端 55 文件 / 428 用例、后端 134 passed / 1 deselected、真实后端 E2E 1 passed；但**没有** CI 闸门，也**没有** 7.2 时代的检索复测。
- 缺口：任务成功率、工具失败率、平均步数、P95、单次 token 成本没有形成每日看板。

## 3. 证据清单

| ID | 结论 | 位置 | 验证 | 状态 |
|---|---|---|---|---|
| E-01 | 19 组路由统一挂载，Lite 条件挂载（裁 7 组） | `backend/app/main.py:286-306` | 代码 | 已验证 |
| E-02 | 会话用 httpOnly Cookie，Secure/SameSite 可配 | `backend/app/auth.py:191` | 代码 | 已验证 |
| E-03 | 写请求做 Origin/Referer 同源校验 | `backend/app/core/csrf.py:60` | 代码 | 已验证 |
| E-04 | 密码 pbkdf2_sha256，可迭代升级 | `backend/app/auth.py:37,47,92` | 代码 | 已验证 |
| E-05 | 语义块表用 halfvec，维度由配置决定 | `backend/app/tables.py` | 代码 | 已验证 |
| E-06 | HNSW 查询开 iterative_scan，避免过滤后召回枯竭 | `backend/app/services/vector_store.py:109-113` | 代码 | 已验证 |
| E-07 | 三路检索并行提交 | `backend/app/services/hybrid_search.py:436,449,456` | 代码 | 已验证 |
| E-08 | RRF K=60，权重 lexical .8 / vector 1.2 / meta 1.5 | `backend/app/services/hybrid_search.py:38,591-593` | 代码 | 已验证 |
| E-09 | 查询向量 LRU 256 / TTL 1h | `backend/app/services/hybrid_search.py:48-85` | `tests/test_retrieval_cache.py` | 已验证 |
| E-10 | 重排失败降级为原序，不 500 | `backend/app/services/hybrid_search.py:304-306`（LLM 重排异常返回原序）、`:368-412`（cross-encoder 失败返回 None 交给上游回退） | 代码 | 已验证 |
| E-11 | LLM 错误分类；401/403/404 不重试 | `backend/app/services/llm.py:69,134,173` | 代码 | 已验证 |
| E-12 | provider 兜底顺序可配 | `backend/app/services/llm.py:678` | 代码 | 已验证 |
| E-13 | Agent 递归上限 12，防工具死循环 | `backend/app/agents/chat_agent.py:730,1105` | 代码 | 已验证 |
| E-14 | 工具预算：总次数、单工具次数、写 1 次 | `backend/app/agents/tool_runtime.py:61-108` | `tests/test_tool_governance.py` | 已验证 |
| E-15 | 工具超时/重试/熔断 | `backend/app/agents/tool_runtime.py:228,264,280` | `tests/test_tool_governance.py` | 已验证 |
| E-16 | 写许可一次性、10 分钟过期 | `backend/app/agents/write_guard.py:31,37,46` | `tests/test_write_guard.py` | 已验证 |
| E-17 | 确认卡用 LangGraph interrupt | `backend/app/agents/chat_agent.py:367,404` | `tests/test_hitl_recovery.py` | 已验证 |
| E-18 | 重启后确认卡兜底：按审计轨迹执行或明确拒绝 | `backend/app/agents/chat_agent.py:854` | `tests/test_hitl_recovery.py` | 已验证 |
| E-19 | 写入可撤回 | `backend/app/services/agent_actions.py:151` | `tests/test_action_linkage.py` | 已验证 |
| E-20 | 四层记忆与会话摘要压缩 | `backend/app/services/memory.py:230,264,377` | 代码 | 已验证 |
| E-21 | Transcribe 控制面独立令牌，空令牌 503 | `backend/app/routers/ops.py:52` | `tests/test_ops.py` | 已验证 |
| E-22 | MCP JSON-RPC 子集 + profile 过滤 | `backend/app/routers/mcp.py:49,80`、`mcp/registry.py:379` | 代码 | 已验证 |
| E-23 | 配置资产 8 表 + 审计 | `backend/app/models.py:730-832`、`services/asset_registry.py` | `tests/test_asset_registry.py` | 已验证 |
| E-24 | worker 启动恢复与 30s 对账 | `backend/app/worker.py:105,139` | `tests/test_ai_job_recovery.py` | 已验证 |
| E-25 | Lite 不装 pgvector、不建向量表 | `backend/app/migrations.py:108`、`main.py:192` | `tests/test_lite_profile.py` | 已验证 |
| E-26 | 学习路径步骤绑定真实视频 | `backend/app/models.py:477`、`routers/learning.py:100` | 代码 | 已验证 |
| E-27 | 学习投入上限 70 小时/周 | `backend/app/routers/learning.py:58` | `tests/test_weekly_hours_limit.py` | 已验证 |
| E-28 | 请求级 trace id 与日志脱敏 | `backend/app/core/observability.py:39,85` | 代码 | 已验证 |
| E-29 | 检索质量 27 条集 66.7% hit@6 | `docs/eval/P2-2.94-summary.json` | 历史评估（2.94/SQLite） | 仅历史证据 |
| E-30 | 块检索 8 条集 25%→100% | `docs/retrieval-tuning.md:176-191` | 人工评估（2026-11-16） | 仅历史证据 |
| E-31 | 双 LLM 通道与四种策略 | `backend/app/services/llm.py`、`backend/app/routers/admin.py` | 双 LLM 报告 + 真实调用 | 已验证 |
| E-32 | 每通道独立超时/重试/退避/no reasoning/提示 | `app_settings.assistant_runtime_settings`、`backend/app/schemas.py` | 设置页 + DB | 已验证 |
| E-33 | SDK 内层重试关闭，业务层统一重试 | `ChatOpenAI(max_retries=0)`、`call_with_retry` / `call_with_fallback` | 代码 + 实测 | 已验证 |
| E-34 | SSE 降级元数据与前端提示 | `provider` / `degraded_from` / `degraded_notice` | 双向坏地址实测 | 已验证 |
| E-35 | Langfuse v4 trace 与 fail-open | `backend/app/core/tracing.py`、`docs/operations/langfuse-tracing.md` | 真实 trace 落库 | 已验证 |
| E-36 | 视频任务用 `job_id` 关联 trace 与业务 | `AiJob.id`、`job_scope(job_id=...)`、`AiJob.video_id` | 代码 + worker 验证 | 已验证（边界见 §4） |
| E-37 | 面试计划/JD 持久化任务队列与刷新恢复 | `services/interview_plan_jobs.py`、`routers/interview.py`、`worker.py`（`interview_plan` 队列、20s 对账） | `tests/test_interview_plan_jobs.py`、`interviewPlanQueue.test.tsx` + 浏览器实测 296s/19 题 | 已验证 |
| E-38 | 本地模型测试期超时下限与动态输出预算 | `services/llm.py`（`LOCAL_TEST_TIMEOUT_FLOOR_S=300`）、`services/interview_plan.py`（计划 900/930、JD 600/630、`_plan_max_tokens`） | 实测 + `docs/interview/2026-12-16-interview-plan-ai.md`、`docs/guides/config-tuning-playbook.md` | 已验证 |
| E-39 | 出题结果缓存、统一对象缓存、版本口径与事件日志 | `services/interview_generation_cache.py`、`services/cache_store.py`、`core/versions.py`、`core/event_log.py`、迁移 `f6a7b8c9d0e1`（`system_event_logs` + 任务表缓存列 + 索引清理） | `tests/test_interview_generation_cache.py` 9 例 + 定向回归 85 项通过；线上 `alembic_version=f6a7b8c9d0e1`、`/health` 返回 `7.6.1`、`ix_*` 索引 114→98；`docs/architecture/2026-12-16-cache-version-logging.md` | 已验证 |

## 4. 缺口与不能吹的部分

> 以下为 2026-12-13 基线时点；2026-12-16 的变化（测试数字、API 路由用例、队列与超时参数）见文末增补。

1. **没有 RLS、没有 tenant_id**：P2 是单租户多用户，隔离靠应用层 `user_id` / `scope` 判断（如 `routers/notes.py:65`）。不能把 P1 的行级安全说成 P2 的。
2. **没有 API 级集成测试**：后端 19 个文件全是 service 直连单测，没有 `TestClient` 打端点验鉴权/越权；前端 E2E 只有 1 条规格。
3. **检索评估过期**：27 条集跑在 2.94 / SQLite / 向量覆盖 0 的库上；7.2 的 pgvector + 98k 块没有复测。引用时必须带版本。
4. **checkpoint 不持久**：LangGraph 用 `MemorySaver`，进程重启后靠 `AgentRun.steps` 兜底，不是真正的持久化图状态。
5. **转写未做端到端验收**：7.2 文档明确记录"真实批量入队与 worker 完成一条新转写"尚未执行，避免消耗转写时长。
6. **没有成本看板**：`AgentRun` 存了 tokens_in/out 与耗时，但没有按请求聚合成本、没有预算告警。
7. **MCP 是子集实现**，不是完整 SDK；没有按客户端划分 scope。
8. **硬沙箱未落地**：现有的是应用策略层软沙箱（白名单、预算、确认、递归上限）。
9. **文档漂移**：README 写“13 个工具”，代码 `tool_registry.py` 实为 18 个。
10. **双 LLM 不是高可用集群（12-13 时点；12-17 补充）**：外部 discovery 网关 429 很密；12-13 本地 35B 在 8G 卡上面试评估 45 秒超时，12-17 已改为本地评估预算 330s / 只试 1 次并走队列重试；2026-12-17 晚生产策略切为 `local_first`（本地优先、外部兜底，已用真实本地/真实外部验证双向降级），但显式快捷选型仍严格单通道；本地/外部是“可用性兜底”，不是“等价替换”。
11. **Trace 不是完整分布式链路**：同进程内可继承 trace；worker 是独立根 trace，靠 `job_id` 关联业务，没有做 W3C `traceparent` 跨进程父子传播。

## 5. 2026-12-16 增补

- **规模更新**：40 个 ORM 模型、74 个 service 模块、19 个路由组（含 `/api/interview` 的简历解析、计划任务、资料档案与面试安排/复盘接口）、18 个受治理 Agent 工具不变；Alembic 14 个 revision，head `f6a7b8c9d0e1`（出题缓存列、`system_event_logs` 与冗余索引清理）。
- **回归更新**：后端 31 个测试文件、184 passed / 2 skipped；前端 60 文件 / 454 用例；在 `test_interview_plan_jobs.py` 与 `interviewPlanQueue.test.tsx` 基础上新增 `test_interview_schedules.py` 4 例与 `interviewScheduleTab.test.tsx` 3 例。
- **面试安排与复盘**：`interview_schedules` / `interview_reviews` 两张表，安排可关联 JD 快照、轮次、高层/老板出席，保存即向 `schedule_items` upsert 周历事件（取消/删除软删、恢复复用同一条）；复盘保存推进为 completed 并支持一键预填下一轮；复盘助手为规则提示，不调 LLM、不扣额度。
- **新能力**：AI 模拟面试计划与 JD 生成（联网搜索 MCP `web_search` + 本题库参考 + 简历解析 + 按题量动态 `max_tokens`）；任务走 `interview_plan_jobs` 表 + RQ `interview_plan` 队列 + 独立 `interview-worker`，按 `user_id` 隔离，刷新自动恢复；本地模型测试期超时放宽（单次 floor 300s / 默认 600s，计划 900/930、JD 600/630）。
- **实测**：120 分钟约 20 题 296s 完成 19 题（`attempts=1`），20 分钟 3 题 66s；此前会报 `local: Request timed out`。
- **面试表述要点**：会讲“为什么同步 HTTP 改队列、超时预算怎么对齐、幂等退额度怎么做”，不把 12-13 旧数字（134 passed / 55 文件 / 428 用例）当现行；调优方法论见 `docs/guides/config-tuning-playbook.md`，队列细节见 `docs/guides/background-tasks.md`。
- **2026-12-16 晚 `d5de91f` 增补（缓存 / 版本 / 日志）**：出题结果缓存按「用户 + 规范化输入 + 提示词 / 结果 / 题库数据 / 模型路由版本」命中，提交命中不扣额度不入队、worker 命中退额度；对象缓存收敛为 `cache_store`（L1 256 条 / 16MB / 上限 60s + Redis L2、2MB 单条上限、20s 熔断降级）；`system_event_logs` 统一事件表记录归档 / 面试安排 / 缓存清理，任务日志新增 `cache_hit`；`core/versions.py` 统一产品 / 缓存 / 日志 / 提示词 / 结果结构版本，管理端新增 `/api/admin/versions`、`/api/admin/event-logs`、扩展 `/api/admin/cache/*`；生产库迁移到 `f6a7b8c9d0e1`，`ix_*` 索引 114→98。测试新增 `test_interview_generation_cache.py` 9 例，本轮定向回归 85 项通过，全量未重跑。

## 6. 2026-12-17 增补（模型快捷选型、退避策略与检索限流）

- **规模与测试更新**：76 个 service 模块（新增 `upstream_rate_limit.py`，2026-12-17 实测）、35 个后端测试文件；新增 `test_upstream_rate_limit.py` 14 例通过（提交 `aa59ca7`），模型选型定向验证后端 49 passed、前端 Vitest 22 passed。
- **模型快捷选型（`e344afb`）**：聊天助手与 AI 面试计划/JD 页支持单次选择本地/外部通道与具体模型；本地默认 Strata `qwen4-35b-a3b-gsq-rco-q3_k_xxs`，外部默认端砚 `deepseek-v4.1-flash-1017`；设置页提供外部常用模型 chips。显式 `local` / `external` 严格单通道，只有 `auto` 才按 `llm_usage_policy` 跨通道兜底。
- **LLM 退避策略**：`services/llm.py` 统一九类错误分类（仅 `network / rate_limit / upstream` 重试，`quota` 文案优先于 429 状态码）、`ProviderThrottle`（外部 0.3s 最小间隔、本地串行、共享冷却单次上限 10s）、`call_with_retry`（默认本地 2 次 / 外部 3 次，指数退避 1.0→8.0s，429 计算 `max(5s, Retry-After, 指数退避)` 封顶 30s，支持 `budget_s`）与 `call_with_fallback`（按 `fallback_order` 跨通道并返回 `CallMeta`；SSE 已吐字不重放）。生产库 2026-12-17 实测：本地 600s/2 次、外部 120s/3 次、退避 1.0→8.0s、策略 `local_first`（12-17 晚设定；`local_only` 版本 `df6b8b05` 保留）。
- **业务差异**：面试计划/JD 与模拟面试评估在本地通道 `max_attempts=1`（计划 900s/预算 930s、JD 600s/630s、评估预算 330s），外部按设置 3 次；模型重试耗尽后才进入 `interview_plan_jobs` 最多 2 次 job 级重试（每次 20 分钟、独立入队）。
- **检索侧限流（`aa59ca7`）**：新增按 URL 复用的 RPM+TPM 60s 滑动窗口（默认 embedding 300 RPM / 150k TPM、rerank 300 RPM / 100k TPM）；embedding 总尝试 5 次（1→30s）、rerank 4 次（1→20s），429 优先 `Retry-After`、无头时指数退避 ±20% jitter 并写共享冷却；其他 4xx 不重试；embedding 锁只包单次 POST，失败降级纯词法；rerank 耗尽返回 `None` 回退 LLM listwise。2026-12-17 真实检索返回 `cross_encoder`、无降级；此前“embedding 本地 bge-m3 / rerank 无重试 / 本地 180s”的旧口径不再适用。
- **面试表述入口**：讲失败处理时说清“错误分类 → 单通道节流/重试 → 同通道换模型 → 跨通道降级”四层，以及显式选型不跨通道；完整材料见 `docs/architecture/2026-12-17-model-backoff-strategy.md`，硅基流动官方口径与每日用量见 `docs/architecture/2026-12-16-siliconflow-rate-limit.md`。

## 7. 2026-12-17 增补（出题 Agent、题库建表方案与真实面试路线）

> 口径：产品版本 `v7.6.1`；本节把“已实现代码”“方案讨论稿”“未来路线”分开写，面试引用不要混。

### 7.1 出题 Agent 已经是独立业务链路

- **代码证据**：`backend/app/routers/interview.py`（题库/知识库/搜索/评估/`plan/jd`、`plan/generate`、`plan/jobs*`、`archives*`、`schedules*`）、`services/interview_plan.py`、`services/interview_input_analysis.py`、`services/interview_plan_jobs.py`、`services/interview_generation_cache.py`、`services/resume_parser.py`、`worker.py` 的 `interview_plan` 队列与独立 `interview-worker`；前端 `InterviewPlanTab.tsx`、`MockInterviewTab.tsx`、`InterviewScheduleTab.tsx`、`QuestionBankTab.tsx`、`InterviewSearch.tsx`。
- **输入理解**：岗位、JD、简历、薪资多写法、目标公司/团队地址、多岗位融合判断；不是单字段模板填空。
- **上下文与生成**：428 题题库 + 知识库 + 项目档案 + 可选联网搜索；生成面试计划 / JD / 追问 / rubric；本地 `qwen4-35b-a3b-gsq-rco-q3_k_xxs` 与外部 `deepseek-v4.1-flash-1017` 可快捷选型，显式单通道，`local_first` 只用于 `auto` 兜底。
- **工程化**：计划/JD 走 `interview_plan_jobs` + RQ `interview_plan` 队列 + 独立 `interview-worker`，有任务日志、刷新恢复、worker 启动对账与 job 重试；同输入 + 提示词 + 题库版本 + 模型路由指纹命中缓存时不联网、不调模型、不扣额度；结果自动归档到资料档案，可继续 Mock、安排、复盘。
- **规模更新**：当前仓库统计 40 个 ORM 模型、20 个后端路由模块、21 个受治理 Agent 工具、37 个后端测试文件、62 个前端测试文件 / 476 用例；不要再用 12-13 的 34 模型 / 19 路由 / 18 工具。
- **验证口径**：出题任务与缓存见 `docs/interview/2026-12-16-interview-plan-ai.md`、`docs/architecture/2026-12-16-cache-version-logging.md`；模型退避与 7800 XT 实测见 `docs/architecture/2026-12-17-model-backoff-strategy.md`、`docs/quality/2026-12-17-local-llm-full-test-7800xt.md`。

### 7.2 题库建表方案（讨论稿，尚未实施）

- **现状（已核实）**：题库真源是 `frontend/src/data/interview/questions.json`（后端构建时复制到 `backend/app/data/interview_questions.json`），428 题：常规 294 / 项目 56 / 手撕 78；`services/interview_library.py` 只读加载 + 词法搜索，`data_version()` 用文件 SHA1 做缓存命名空间；**没有** `created_at / updated_at / category / references` 字段，也没有运行时写入路径。
- **已发现的隐患**：前端 `QuestionBankTab` 一次请求 `limit=400`，而题库有 428 题，存在展示截断；新增“新题区”必须改服务端筛选/分页，而不是继续把摘要全拉到浏览器过滤。
- **推荐方案（待评审）**：PostgreSQL 主库 + 混合建模——主表 `interview_questions` 放 `id / zone / status / track / type / difficulty / domain / created_at / updated_at / published_at / version`；`rubric / follow_ups / tags / extra` 用 JSONB；引用独立子表 `interview_question_citations`（类型、标题、作者、URL、页码、引用片段、访问时间）；分类拆轴（行业 / 岗位 / 技术栈），规范版用 `question_categories` + 关联表，轻量版先 `domain + role_family + tags`。
- **分阶段**：Phase 1 新题区表与老 JSON 合并读（加题库版本号做缓存失效）→ Phase 2 428 题幂等迁移、JSON 降为构建快照 / Lite 导出 → Phase 3 增量 embedding + rerank。AI 生成题只能进草稿，人工审核后发布。
- **不能吹**：这套表目前只在讨论稿里，**没有建表、没有迁移、没有管理 API**；面试时定位为“数据库选型与演进方案”，不是上线成果。完整讨论见 `docs/interview/2026-12-17-question-bank-new-area-discussion.md`。

### 7.3 真实面试场景（规划，未实现）

- **可复用的当前底座**：出题计划 / JD、428 题题库与检索、Mock 轮次 + `/api/interview/evaluate` LLM 评分、转写队列、缓存、归档与复盘、双 LLM 兜底/HITL 审计。
- **真实落地要补的硬缺口**：候选人简历/邮箱整合与邀约、WebRTC 笔记本 + 手机双机位、实时 ASR、自适应选题状态机（按作答状态决定追问/换题/难度）、评分校准与低置信度人工复核、录音录像走对象存储且只存元数据+URL、授权/保留期/删除等合规。
- **面试表述**：先讲“为什么出题 Agent 是一大块”，再讲“题库需要从 JSON 升级到数据库管理”，最后讲“真实面试是分阶段演进，不把 Mock 当生产系统”。配套图见 `docs/interview/index.html#interview-arch` 的 02B / 02C。
