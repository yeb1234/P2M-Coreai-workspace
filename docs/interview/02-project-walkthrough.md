# P2 灵境工作台 · 20–25 分钟代码领读

> 状态：现行（2026-12-17 同步出题 Agent、题库建表方案、模型退避与检索限流；规模口径为 40 ORM 模型 / 20 路由 / 21 工具；代码基线仍以 2026-12-13 `1d313d7` 为起点，12-16/17 变化见各节注记、§9 与文末口径）
>
> 用一条真实请求串起来：用户在「灵境小助手」里问“帮我把这节 FastAPI 依赖注入的笔记存下来”。
> 这一条请求会同时穿过入口、鉴权、检索、Agent、工具治理、HITL 确认、写库与审计；如果主模型不可用，还会经过双 LLM 通道切换。

## 彩色架构

```mermaid
flowchart TB
  subgraph U["使用面"]
    M["P2 Media<br/>80 / 12302"]
    I["面试备考<br/>题库 / 计划 / Mock / 安排"]
    T["P2 Transcribe<br/>127.0.0.1:12703"]
    L["P2 Lite<br/>12305 / 12705"]
  end

  subgraph E["入口层"]
    N["Nginx<br/>静态资源 + /api 同源反代"]
    CS["CSRFGuardMiddleware<br/>Origin / Referer 同源"]
    AU["JWT 会话<br/>httpOnly Cookie"]
  end

  subgraph A["应用层 FastAPI"]
    R["20 路由模块"]
    OPS["/api/ops<br/>X-Ops-Token"]
    AG["LangGraph ReAct<br/>recursion_limit=12"]
    TR["GovernedToolSet<br/>21 工具 / 预算 / 超时 / 熔断"]
    HITL["interrupt 确认卡<br/>写许可一次性"]
    IP["出题 Agent / 面试计划任务<br/>interview_plan_jobs"]
  end

  subgraph D["数据层"]
    PG[("PostgreSQL 17<br/>40 模型 + 428 题 JSON + content_chunks")]
    HNSW["HNSW 索引<br/>ef_search + iterative_scan"]
    RD[("Redis 7<br/>队列 / 缓存 / 限流")]
  end

  subgraph W["异步层"]
    Q["RQ<br/>ai_jobs / summary_jobs / interview_plan / background"]
    WK["worker / interview-worker<br/>SimpleWorker + 启动恢复"]
  end

  subgraph X["模型与工具"]
    LLM["本地 Qwen4 / 外部 DeepSeek<br/>OpenAI-compatible + 兜底"]
    EMB["Embedding"]
    RR["bge-reranker-v2-m3"]
    MCP["MCP 子集<br/>initialize / tools / call"]
  end

  M --> N
  I --> N
  L --> N
  T --> OPS
  N --> CS --> AU --> R
  R --> AG
  R --> IP
  IP --> Q
  AG --> TR
  TR --> HITL
  TR --> MCP
  AG --> PG
  AG --> RD
  R --> PG
  PG --- HNSW
  Q --> WK
  WK --> PG
  WK --> RD
  AG --> LLM
  R --> EMB
  R --> RR

  classDef use fill:#E8F4F3,stroke:#12A5A0,color:#0B3B3A
  classDef edge fill:#EEF3FB,stroke:#3D6FB4,color:#16324F
  classDef app fill:#F3EFFB,stroke:#7A5AB8,color:#2E1F52
  classDef data fill:#FDF2E3,stroke:#C98A2E,color:#4A3008
  classDef async fill:#FBEFF0,stroke:#C25560,color:#4C1B24
  classDef model fill:#EDF6E9,stroke:#5C9A4E,color:#1E3A17

  class M,T,L,I use
  class N,CS,AU edge
  class R,OPS,AG,TR,HITL,IP app
  class PG,HNSW,RD data
  class Q,WK async
  class LLM,EMB,RR,MCP model
```

实线均为当前代码已接通；硬沙箱、持久化 checkpoint、成本看板属于计划项，不画进主图。

## 1. 业务场景与 Demo 入口（2 分钟）

**看什么**：一个页面里同时有视频库、学习路径、待办日历和助手。助手回答不是通用知识，而是“你库里第 12 分 30 秒那段”。

**为什么这样设计**：学习类产品最贵的是“知道下一步看哪个视频”。把路径步骤绑定真实 `video_ids`（`models.py:477`），规划就不会产出不存在的课。

**证据**：`routers/learning.py:100` 用 `Video.id.in_()` 回查标题与时长；`learning.py:58` 限制每周投入 ≤70 小时。

**最可能追问**：这跟 Notion + ChatGPT 拼起来有什么区别？
**答**：区别在“证据可回跳”。检索片段带 `video_id/start_sec`，路径步骤带 `video_ids`，助手回答能落回具体视频时间点。

## 2. 请求入口与身份上下文（3 分钟）

**看什么**：`POST /api/assistant/chat/stream` 先判断是不是 `resume`：新请求才扣限流与额度，续跑不重复扣（`routers/assistant.py:267-278`）。

**为什么这样设计**：HITL 的续跑如果重复计费，用户点一次“确认”就会被扣两次额度；这是产品语义问题，不是技术细节。

**证据**：`assistant.py:260` SSE 入口；`main.py:280` CSRF；`auth.py:214` 取用户；`auth.py:191` httpOnly Cookie。

**最可能追问**：为什么不用 EventSource？
**答**：EventSource 只支持 GET，而对话要 POST 带上下文。前端用 `fetch + ReadableStream` 手写 SSE 解析（`frontend/src/lib/videoApi.ts:523`）。

## 3. 数据读取、检索与上下文组装（4 分钟）

**看什么**：一次检索同时发三路：词法、向量、元数据，线程池并行（`hybrid_search.py:436,449,456`），RRF 融合后再重排。检索不是“把 query 丢给向量库”，而是先把 query 处理干净，再让三路各自发挥长处。

**3.1 查询改写：规则式，不占 LLM 延迟**

- 迭代剥口语：“那个啥 / 帮我找一下 / 怎么弄来着”，最多 8 轮，避免链式口语一次删不干净。
- 术语中英扩展：“垃圾回收 → GC / garbage collection”“依赖注入 → dependency injection / DI”；原词保留，只追加，不替换。
- 指代消解只用于检索：“那它呢 / 这个怎么用”会把上一条用户消息的关键词拼进来；但判断保守，有英文、数字或足够长的实体就不补，避免上文淹没当前问题。
- 意图判断吃的是“剥完口语的关键词版”，不是原始 query；前端 `clientPrompts.ts` 有一份同源规则。

**3.2 词法通道：保精确**

- PostgreSQL `pg_trgm`，不是 SQLite FTS5；中文 FTS 默认分词不可用。
- 检索单位是 `content_chunks`，约 565 字的完整语义块，不是碎片字幕。
- 块模式下不用 trigram 相似度：565 字块 vs 短 query 相似度天然低，压阈值会让 GIN 返回几万行、单次 1.2 秒；改成抽关键词走 `ILIKE`，实测约 8ms。
- 英文/代码 token 用 `ILIKE` 精确召回；有 Java 黑名单，`java` 不能命中 `javascript`，否则“学 Java”会被 JS 课灌满。
- 有上位概念扩展：`java` 额外召回 `springboot / spring boot / junit / jvm / maven`，但只扩召回，不直接抬排序。

**3.3 元数据通道：保课程路径**

- 查课程名、章名、课时名、文件路径，解决“库里没有一句话说这是第五章 jQuery，但路径里有”的问题。
- 用文档频率做闸门：`df > 2000` 的泛词直接丢；至少有一个 `df <= 600` 的具体词才让路径通道参与决策。
- 每个视频最多贡献一条候选，避免同一门课占满名额。
- `meta_score` 下限 0.30；泛词只命中一个词的 0.15 候选会被丢掉。

**3.4 向量通道：保语义**

- pgvector HNSW，embedding 走 SiliconFlow `BAAI/bge-m3`，1024 维（2026-12-16 起不再走本地 LM Studio）。
- 查询向量有进程内 LRU：最多 256 条、TTL 1 小时；只缓存 query 向量，不缓存整页检索结果。
- embedding 客户端有按 URL 共享的 RPM + TPM 60 秒滑动窗口（默认 300 RPM / 150k TPM）；429 优先 `Retry-After`、否则指数退避 ±20% jitter（1→30s），共 5 次尝试；5xx/408/409/425/网络异常重试，其余 4xx 直接失败；Session 锁只包单次 POST，不锁整批。仍失败抛 `EmbeddingError`，检索降级为纯词法，绝不返回零向量。
- HNSW 查询开 `iterative_scan`，过滤后召回不足时继续扫，避免 `category_id` 过滤把候选打空。

**3.5 并行、融合与重排**

- 词法、元数据、query embedding 三路放固定 3 线程池并行；向量检索等 embedding 完成后再跑。
- RRF（Reciprocal Rank Fusion），`k=60`；默认权重：`lexical=0.8`、`vector=1.2`、`meta=1.5`。meta 权重高是因为“整个视频在讲这个”是强证据，但路径只能证明课程对、不能证明片段对，所以还要留 rerank 用正文纠正。
- 先试 SiliconFlow cross-encoder rerank（`BAAI/bge-reranker-v2-m3`，默认 300 RPM / 100k TPM，4 次尝试、1→20s 退避、429 读 `Retry-After`、共享冷却）；耗尽或配置错误返回 `None`，再退 LLM listwise rerank。
- LLM rerank 超时 8 秒，失败返回原序，不能让检索挂掉。
- `local_only` / `local_first` 会跳过外部 rerank，避免本地优先时白等外部超时；代价是排序质量下降。
- 重排前做 `dedupe_overlapping()`，同一视频最多 2 条，时间重叠超过阈值的丢掉；重排后再去重一次。最近还修了“同一段被两个 segment_id 索引”的重复：按 `segment_id` + 正文指纹去重。
- 最后过滤整块推广内容，补课程/章/课时/上一节/下一节等 `meta`；`meta` 不参与排序，只给前端和模型当路径上下文。

**最可能追问：RRF 权重怎么定的？**

**答**：不是网格搜出来的最优解，是按失败样本调的。元数据通道给 1.5，是因为“课程名命中”比“正文偶然出现”更可信；词法 0.8 低于向量 1.2，是因为 ASR 字幕错字多。这是工程判断，不是论文结论。

**最可能追问：某一路挂了怎么办？**

**答**：embedding 失败退纯词法；rerank 失败返回原序；元数据通道被 df 闸门挡住只是少一路证据。检索层不允许因为某一路异常整体 500。

## 4. 意图、工具与双 LLM 调用链（5 分钟）

**4.1 意图识别：规则分流，不让模型自由发挥**

- 核心在 `configs/prompts/clientPrompts.ts` 的 `detectIntent()`，前端聊天面板调用；`frontend/src/lib/intentRouter.ts` 是更早的 search/summary/chat 路由，当前主链路以 `clientPrompts.ts` 为准。
- 先剥口语，再按优先级短路：`note-save` → `interview-question`（页面是面试页时优先）→ `learning-path` → `course-recommend` → `study-summary` → `coding-helper` → `question-answer / knowledge-qa` → `task-planning` → `knowledge-qa`。
- 都不命中返回 `null`，保留手动模板/默认聊天，不硬猜。
- 为什么不用 LLM 分类：主链路要快、可解释、可测试；正则加页面上下文已经覆盖高频路径。多一次 LLM 调用会多一层不确定性，还会把“什么是闭包”误判成聊天。

**4.2 工具治理：意图决定最小工具集**

- `build_governed_toolset(intent)` 按意图挂不同工具；`question-answer` 是零工具包，避免概念题乱调视频工具。
- `_needs_video_references()` 决定是否生成视频卡片：课程推荐必给；概念问答给延伸推荐；面试题/知识库问答只有用户明确说“视频/课程/讲过”才给；学习总结、任务拆解不给。
- 页面上下文 `page_context` 注入 prompt，例如当前题号、当前文章、当前视频、当前笔记；面试页说“这题”才能指到当前题。
- 工具不是全开放：18 个 `ToolSpec` 统一注册，按能力包裁剪；执行时再过预算、超时、重试、熔断。
- 写许可只能由 post-model hook 在用户点“确认执行”后发放，工具侧消费一次就失效（`write_guard.py`）。模型自己传 `confirm=true` 不算用户确认。

**4.3 双 LLM：两条通道，策略存在数据库里**

- 本地：`host.docker.internal:47832/v1`（Strata 引擎），Qwen4-35B-A3B-Compact；外部：`discovery-api.intern-ai.org.cn/v1`，默认 DeepSeek V4.1 Flash（`deepseek-v4.1-flash-1017`）。
- 两条通道各自保存超时、最大尝试、退避、no reasoning、系统提示追加、报错提示、降级提示。
- 四种模式：`local_first`、`external_first`、`local_only`、`external_only`；2026-12-17 晚生产库实测为 `local_first`（本地优先、外部兜底；`local_only` 版本 `df6b8b05` 保留作断网演示）。聊天助手与 AI 面试计划支持快捷选具体通道/模型：显式选 `local` 或 `external` 时严格单通道，不跨通道切换；只有 `auto` 才按策略 `fallback_order` 兜底。
- 业务代码不写死模型；`ProviderRuntime` + `build_chat_model` + `fallback_order` 把“模型是谁”变成配置。详细错误分类与实测见第 6 节，完整策略见 `docs/architecture/2026-12-17-model-backoff-strategy.md`。

**最可能追问：意图识别会不会误判？**

**答**：会，所以它只做“分流”，不做权限。误判的代价是工具集不对或卡片多给/少给，不会越权写库；写操作还有 HITL 和一次性写许可兜底。办公场景里客户端传上来的意图不能全信，服务端还要按权限和工具白名单再校验一次。

## 5. 状态持久化、异步任务与写回（3 分钟）

**看什么**：会话、消息、摘要、长期记忆、AgentRun、AgentAction 六类状态分层落库。

**为什么这样设计**：对话上下文不能无限塞进 prompt。`load_conversation` 只带摘要 + 最近 N 条（`memory.py:230`），超出部分压缩成 summary（`:264`）。

**证据**：`models.py:537`（AgentRun 存 input/output/steps/tokens/latency）；`agent_actions.py:151`（撤回）。

**最可能追问**：为什么摘要要用模型生成，不用规则截断？
**答**：规则截断会丢“用户说过不想学后端”这类约束；摘要保留语义。代价是多一次 LLM 调用，所以只在超过窗口时触发。

## 6. 双 LLM 兜底、失败恢复与成本（5 分钟）

**6.1 通道级配置**

- 两条 OpenAI 兼容通道同时保存在 `app_settings.assistant_runtime_settings`，设置页可手动切换。
- 每条通道独立保存：`timeout_s`、`max_attempts`、`retry_base_delay_s` / `retry_max_delay_s`、`no_reasoning`、`prompt_suffix`、`error_hint`、`degraded_notice`。
- 2026-12-17 晚生产库实测：本地 600s / 2 次；外部 120s / 3 次；退避 1.0→8.0s；两通道 no reasoning=true；`llm_usage_policy=local_first`（本地优先、外部兜底）。
- 面试评估/计划是长结构化输出，不走通用短超时：模拟面试评估本地预算 330s / `max_attempts=1`（外部按设置 3 次）；面试计划本地单次 900s / 总预算 930s，JD 600s / 630s，本地均 `max_attempts=1`，失败后走队列 job 级重试（最多 2 次、每次 20 分钟）。
- 当前默认生产策略 `local_first`（2026-12-17 晚设定）下，本地失败会自动切外部并展示“已切换到外部 DeepSeek 通道”提示；`auto` 按 `fallback_order` 跨通道，显式选本地/外部仍严格单通道。断网演示可切回 `local_only`。

**6.2 错误分类与重试**

- `classify_llm_error()` 九类：`network / auth / not_found / rate_limit / quota / upstream / bad_response / config / unknown`；只有 `network / rate_limit / upstream` 可重试。
- 401/403/404：不重试，key/路径/模型名错；402 或 `insufficient_quota` 文案：不重试（文案判断优先于状态码，避免把余额不足的 429 当限流重试）。
- 429 单独处理：`delay = min(max(5.0, Retry-After 或 0, 指数退避), 30.0)`，支持 `Retry-After` 响应头与文案 `try again in Ns`；写入 provider 共享冷却（`ProviderThrottle.block_for` 单次封顶 10s，和 30s 计算上限是两层参数）。
- 每个 provider 有 `ProviderThrottle`：外部最小间隔 0.3s，本地 `serialize=True` 串行；429/5xx 时整个 provider 一起冷却，避免多请求同时猛撞。
- `call_with_retry` 支持 `budget_s` 总预算，超预算不再重试；普通退避无 jitter，外层有 0.3s 最小间隔兜底。
- `ChatOpenAI` 的 SDK `max_retries` 固定为 0，重试只由业务层 `call_with_retry` / `call_with_fallback` 控制。之前 SDK 内层重试 + 业务外层重试叠加，设置页写 2 次实际可能打 4–9 次，面试评估从 75s 拖到 300s+。
- `call_with_fallback()` 返回 `CallMeta`：实际 provider、是否 degraded、从哪个通道降级、尝试次数、耗时、最后一次错误、各通道错误列表、降级提示。

**6.3 SSE 与重任务边界**

- 同步聊天：先按 fallback 顺序逐通道预建模型；首通道缺配置/失败不阻断后续 provider。
- SSE 流式：逐通道预建 `provider_models`，缺配置通道跳过；**已经吐 token 后不重放整轮**，只在还没吐字时切通道。
- 前端 SSE `done` 事件返回 `provider` / `degraded_from` / `degraded_notice`，聊天面板显示“主通道失败，这条回答由备用模型生成”+ 通道自定义提示。
- 重任务不能拿短交互超时去等本地 35B：当前面试计划本地 900s / 预算 930s、JD 600s / 630s、模拟面试评估本地预算 330s，且本地 `max_attempts=1`，避免失败重试把队列占满。

**6.4 四层防线**

| 层 | 机制 | 证据 |
|---|---|---|
| 工具 | 超时、有限重试、熔断、结果截断 | `tool_runtime.py:228,264,280,340` |
| 模型 | 错误分类、provider 节流/共享冷却、指数退避、429 `Retry-After`、预算、跨通道降级（显式选型严格单通道）、SSE 不重放 | `llm.py`、`chat_agent.py`、`interview_plan.py`、`interview_ai.py` |
| 检索上游 | embedding / rerank 共享 RPM+TPM 滑动窗口、429/5xx 重试 + 共享冷却；失败退纯词法 / LLM listwise | `upstream_rate_limit.py`、`embeddings.py`、`rerank_client.py` |
| 任务 | RQ 20 分钟超时、启动恢复、运行期 20s 对账、最多 2 次 job 重试 | `worker.py`；`interview_plan_jobs.py` |
| 交互 | HITL 确认；进程重启后按审计轨迹兜底 | `chat_agent.py` |

**6.5 实测结论**

- **2026-12-13 快照（历史）**：外部正常时简单对话 0.7–1.4s，面试评估 13.8–19.9s；本地简单对话 2.53s、面试评估 45.12s 超时 502（当时本地超时 45s）。该快照现在只用于说明“为什么后来放宽超时并队列化”。
- **2026-12-17 现行口径**：本地 120 分钟 / 20 题面试计划 304.1s 完成（v7.3.1 验收）；真实检索返回 `cross_encoder`、无降级；`test_upstream_rate_limit.py` 14 例通过，模型选型定向后端 49 passed / 前端 22 passed。
- 双向 SSE 兜底在 2026-12-13 验证过（外部坏地址 → 本地 16.455s；本地坏地址 → 外部 1.068s）；2026-12-17 晚在 RX 7800 XT 机器上用真实本地 Qwen4 + 真实外部 V4.1 Flash 复验 `call_with_fallback`：`local_first` 本地故障 → 外部成功（346–386ms，`degraded_from=local`），`external_first` 外部故障 → 本地成功（205ms，`degraded_from=external`）；显式快捷选型不走跨通道。详见 `docs/quality/2026-12-17-local-llm-full-test-7800xt.md`。
- 完整矩阵与风险见 `03-interview-script.md` 第 3 题和 `04-test-and-evaluation.md` 第 4 节，不在两份材料里重复。

**最可能追问：为什么 SDK 不自己重试？**

**答**：SDK 内层重试和业务外层重试叠加，实际尝试次数不可见、不可配，还会把一次 75s 的评估拖到 300s+。重试必须只有一个控制面，所以 SDK `max_retries=0`，业务层统一记录 `llm_attempt`。

## 7. Trace、评估与安全回归（3 分钟）

**7.1 先把四个 ID 分开**

| ID | 作用 | 证据 |
|---|---|---|
| `request_id` | 一次 HTTP 请求；16 位 hex；响应头 `X-Request-ID`；500 错误体也带 | `core/observability.py` |
| `run_id` / `session_id` | 一轮对话 / 一个会话；落 `AgentRun`，记录 tokens、latency、model、steps | `models.py:537` |
| Langfuse `trace_id` | 观测链路；`chat_scope` / `job_scope` / `retrieval.hybrid` | `core/tracing.py` |
| `AiJob.id` / `video_id` / `segment_id` | 视频任务 / 视频 / 检索块，是业务主键，不是 trace ID | `models.py:137`、`Hit` |

**7.2 一条视频回答的溯源链**

> HTTP `request_id` → 对话 `run_id/session_id` → Langfuse `trace_id` → `retrieval.hybrid` span → `Hit` 里的 `segment_id/video_id/start_sec/end_sec` → 前端可跳转的视频片段

- `Hit` 含 `segment_id`、`video_id`、`video_title`、`filepath`、`category_id`、`start_sec`、`end_sec`、`text`、`lexical_score`、`vector_score`、`meta_score`、`rerank_score`、`sources`、`meta`。
- Agent 工具调用检索后，`take_search_hits()` 保留模型真正看过的命中；生成回答后不再跑第二次检索，避免“正文引用 A、卡片却是 B”。
- 引用卡片字段：`video_id`、`video_title`、`folder_path`（只给相对层级，不给磁盘路径）、`meta`（课程/章/课时/第 N 节/上一节/下一节）、`start_sec`、`end_sec`、`text` 截断 200 字、`score`。
- 正文里的《视频标题》会反向匹配视频表，生成 `mentioned_videos`，前端把书名号渲染成可点跳转；这是“模型不可能凭空输出 video_id”的补丁。

**7.3 视频任务失败怎么查**

> `AiJob.id` → worker `job_scope(job_id=...)` → `job.ai_job` trace → stage/error → `AiJob.video_id` → 具体视频

- worker 没有 HTTP 请求时，用 `job_id` 当 `request_id`。
- `job_scope()` 建根 observation `job.ai_job`，内部阶段再开 `span`。
- `AgentRun` 记对话侧 tokens/延迟；`AgentAction` 记写操作与撤回；`AiJob` 记转写/总结的任务状态、stage、error。

**7.4 边界**

- Langfuse 是 fail-open：没配、连不上、SDK 导入失败都退化成 no-op，不影响业务。
- 目前 worker 是独立根 trace，不是靠 W3C `traceparent` 从 HTTP 一路父子传下去；跨进程靠 `job_id` 关联业务，不是完整的分布式链路。
- 视频处理内部的 ffmpeg/Whisper 子阶段没有全部拆 span；这是个人项目的观测边界，不是企业级全链路。

**最可能追问：有评估集，为什么不上 CI 闸门？**

**答**：评估还没迁到 7.2 的 pgvector 库，跑一次要连真实数据；现在只是脚本可复现。上 CI 的前提是固定数据快照与阈值归属，这两件还没做。

**最可能追问：后端重启，用户手里的确认卡怎么办？**

**答**：`MemorySaver` 的暂停点没了。`_recover_stale_write` 从 `AgentRun.steps` 取回待写工具与参数：用户确认过就执行一次，取消就只记取消，找不到就明确报“重新发起”，绝不吞掉确认。

## 8. 架构取舍、限制与下一步（1 分钟）

- **取舍 1**：单库同时做 OLTP 与向量，省掉一套向量数据库；代价是 HNSW 索引吃内存，Lite 必须裁掉。
- **取舍 2**：转写独立控制面、共享数据面，避免双写；代价是控制台依赖主后端可用。
- **取舍 3**：配置进 PG 版本库而不是 Git，让非工程用户也能改提示词并留审计；代价是两套历史需要人工对齐。
- **取舍 4**：双 LLM 通道换可用性，但本地 35B 不是高可用集群，`local_only` 下本地挂了不会自动切外部；显式快捷选型严格单通道。重任务靠独立队列 + 900s/930s 预算 + 本地 `max_attempts=1` 控制风险，不能假装本地和外部等价。
- **下一步**：把检索评估迁到 7.2 数据快照 → 接入 CI 阈值 → 补 API 级越权测试 → checkpoint 换持久化存储 → 补 token 成本聚合与看板 → 硬沙箱评估 gVisor。

## 9. 出题 Agent 与面试业务线（2026-12-17 增补，3 分钟）

> 主链路之外的第二条业务线；彩色功能图见 `docs/interview/index.html#interview-arch` 的 02B / 02C，完整方案见 `docs/interview/2026-12-17-question-bank-new-area-discussion.md` 与 `docs/interview/2026-12-16-interview-plan-ai.md`。

**1. 出题 Agent 为什么不是一次 prompt**

- **输入理解**：`services/interview_input_analysis.py` + `resume_parser.py` 处理岗位、JD、简历、薪资多写法、目标公司/团队地址与多岗位融合判断。
- **上下文装配**：从 428 题题库、知识库、项目档案取参考，可选联网搜索；不是让模型凭空编题。
- **生成与异步**：`POST /api/interview/plan/generate`、`/plan/jd` 返回 202，落 `interview_plan_jobs`，由 RQ `interview_plan` 队列和独立 `interview-worker` 执行；有进度日志、刷新恢复、worker 对账与最多 2 次 job 重试。
- **缓存与成本**：`services/interview_generation_cache.py` 用“用户 + 规范化输入 + 提示词 / 结果结构 / 题库版本 + 模型路由”指纹；命中不联网、不调模型、不扣额度；任务日志记 `cache_hit`，worker 命中会退额度。
- **模型选型**：计划 / JD 页与聊天助手都能显式选本地 Qwen4 或外部 DeepSeek V4.1 Flash；显式单通道，只有 `auto` 按 `local_first` 兜底。重任务用 900s/930s（计划）、600s/630s（JD）、评估 330s 预算。
- **结果去向**：自动归档 `interview_archives`，可继续 Mock、安排、复盘；`interview_attempts / card_states / question_reports` 记录练习与反馈。

**2. 题库管理：当前 JSON，未来 PostgreSQL 混合建模（讨论稿，未实施）**

- 现状：`frontend/src/data/interview/questions.json` 428 题（常规 294 / 项目 56 / 手撕 78），后端只读检索；没有运行时写入、没有 `created_at/updated_at/category/references`。前端 `QuestionBankTab` 一次拉 `limit=400`，已有截断隐患。
- 推荐：PostgreSQL 主表 `interview_questions`（`id/zone/status/track/type/difficulty/domain/created_at/updated_at/published_at/version`）+ JSONB（`rubric/follow_ups/tags/extra`）+ 子表 `interview_question_citations` + 分类表/关联表；行业、岗位、技术栈拆轴，不塞进一个 `category`。
- 分阶段：Phase 1 新题区表叠加读取（缓存 key 加题库版本号）→ Phase 2 428 题幂等迁移、JSON 降为快照/Lite 导出 → Phase 3 增量 embedding/rerank。**目前只写到讨论稿，不要讲成已建表。**

**3. 真实面试场景：规划，不是现有能力**

- 可复用：出题/计划、题库检索、Mock 轮次 + `/api/interview/evaluate` LLM 评分、转写队列、缓存、归档复盘。
- 待补：简历/邮箱整合与邀约、WebRTC 笔记本 + 手机双机位、实时 ASR、自适应选题状态机（按作答状态追问/换题/调难度）、评分校准与人工复核、录音录像对象存储（库只存元数据+URL）与授权/留存合规。
- 面试口径：先讲清“当前 Mock + 出题 Agent 已做到哪”，再讲“真实面试需要哪些硬前提与分阶段路线”，不用 Mock 页面冒充生产面试系统。

> 办公迁移视角不在这份代码领读里展开，统一放在 `03-interview-script.md` 第 5 题，避免两份材料重复。
