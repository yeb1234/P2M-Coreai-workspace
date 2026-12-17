# P2 面试文稿

> 状态：现行（2026-12-17 同步出题 Agent、题库建表方案、真实面试规划、模型退避与检索限流；起始基线 2026-12-13 `1d313d7`，12-16/17 新口径见第 3 题、出题 Agent 专节及文末注记）
>
> 用途：面试口述版。代码细节见 `02-project-walkthrough.md`，证据清单见 `01-project-evidence.md`，测试口径见 `04-test-and-evaluation.md`。
>
> 数字来源：模型与测试数字以 2026-12-17 文档为准——完整策略见 `docs/architecture/2026-12-17-model-backoff-strategy.md`，硅基流动限流见 `docs/architecture/2026-12-16-siliconflow-rate-limit.md`；最近一次全量测试基线为 2026-12-16 v7.6.1（后端 191 passed / 2 skipped，前端 61 文件 / 463 用例），12-17 新增 `test_upstream_rate_limit.py` 14 例通过、全量未重跑。

## 30 秒电梯版

> 这个项目面向**想在本地把视频课学成体系的人**：视频、字幕、笔记、待办、日程各散一处，收藏夹不会告诉你下一步看什么。
>
> 我**独立设计并实现**了 P2 灵境工作台，一条链路从“上传视频”走到“助手按你的库回答并生成学习路径”。
>
> 关键设计是**三路混合检索 + 受治理工具层 + 双 LLM 兜底**：检索片段必须能回跳到视频时间点，写操作必须人工确认后才落库；`auto` 策略下外部 DeepSeek 失败可切本地 Qwen4、本地失败可切外部，快捷显式选型则严格单通道。
>
> 目前用 **14,369 个视频、98,473 个语义块**验证了检索链路；最近全量测试（2026-12-16 v7.6.1）前端 **463** 个用例、后端 **191 passed / 2 skipped**，12-17 新增限流单测 14 例。重任务有明确边界：本地计划 900s / 预算 930s、评估预算 330s，本地只试 1 次，失败后走独立队列重试，不把页面挂死。

## 2 分钟 STAR

**S（20 秒）**

个人学习场景，视频课存在本地，字幕是 ASR 产物，错字多、句子碎。市面上的笔记工具不理解视频，通用助手不知道我的库和进度。约束是：一台带消费级显卡的机器、局域网自建、不能把视频传到公有云。

**T（15 秒）**

我要交付一个能日常用的工作台：视频能检索到时间点、学习路径每一步都指向真实视频、助手能读写我的笔记和日程但不能乱写；外网断了还能用本地模型兜底。

**A（70 秒）**

入口是 Nginx 同源反代到 FastAPI，登录走 httpOnly Cookie，写请求过 CSRF 同源校验。

检索层做了三路并行：pg_trgm 词法、pgvector HNSW 向量、视频元数据通道，RRF 融合后 cross-encoder 重排。查询先做规则改写和指代消解，不占 LLM 延迟。做三路不是因为时髦，是单词法对口语查询不稳、单向量对技术术语不稳，元数据通道解决“整门课在讲这个”。

Agent 层用 LangGraph ReAct，但工具不是全开放：前端规则先判意图，意图决定本轮工具白名单与预算；执行时再过超时、重试、熔断。写操作走两段式：`interrupt` 出确认卡，用户点确认后 hook 才发一次性写许可，工具消费后失效；写入落审计表，可在消息里撤回。

LLM 做了双通道：外部 DeepSeek V4.1 Flash 和本地 Strata 的 Qwen4，四条策略 `local_first / external_first / local_only / external_only`；聊天和面试出题还能快捷选具体通道/模型，显式选型严格单通道，`auto` 才按策略兜底。每条通道独立超时、重试、退避、no reasoning、提示追加和降级文案；错误先分类再重试，SDK 不自己重试，统一由业务层控制。

异步侧 RQ 三条队列，worker 启动会 requeue 中断任务、对账 DB 队列，运行期 20 秒校对一次。

**R（25 秒）**

当前库（2026-12-17 实测）14,369 个视频、98,473 个语义块、566 万条字幕。最近全量测试基线（2026-12-17 晚 v7.6.1，RX 7800 XT + 本地 Qwen4 + SiliconFlow）后端 228 passed / 2 skipped（35 个测试文件），前端 61 个文件 469 个用例通过；详见 `docs/quality/2026-12-17-local-llm-full-test-7800xt.md`。

2026-12-16/17 口径：本地 120 分钟 20 题面试计划 304.1 秒完成；真实检索返回 `cross_encoder`、无降级；模型快捷选型定向测试后端 49 passed、前端 22 passed。

限制我也说清楚：外部 discovery 网关 429 很密，现在靠错误分类 + 退避 + 预算兜底；2026-12-17 晚生产策略是 `local_first`（本地优先、外部兜底），真实本地/真实外部双向兜底已验证，外部调用会按量计费并提示；显式选本地/外部仍是单通道；检索评估还停在旧版本，是下一步要补的。

## 五个必答问题

### 1. 检索怎么做的

**一句话：三路召回 + RRF 融合 + 重排兜底，任一路挂了都不影响整体返回。**

1. **查询改写，不走 LLM**
   - 规则式剥口语：“那个啥 / 帮我找一下 / 怎么弄来着”，最多 8 轮。
   - 术语中英扩展：“垃圾回收 → GC / garbage collection”；原词保留，只追加。
   - 指代消解只用于检索：“那它呢”会把上一条用户消息的关键词拼进来，但判断保守，有英文/数字/长实体就不补。
   - 目标是小于 1ms，不给聊天主链路再加 1–2 秒。

2. **词法通道：保精确**
   - PostgreSQL `pg_trgm`，不是 SQLite FTS5；中文 FTS 默认分词不可用。
   - 检索单位是 `content_chunks`，约 565 字的完整语义块，不是碎片字幕。
   - 块模式下不用 trigram 相似度：565 字块 vs 短 query 相似度天然低，压阈值会让 GIN 返回几万行、单次 1.2 秒；改成抽关键词走 `ILIKE`，实测约 8ms。
   - 英文/代码 token 精确召回；`java` 有黑名单，不能命中 `javascript`；同时扩召回 `springboot / junit / jvm / maven`，但只扩召回，不直接抬排序。

3. **元数据通道：保课程路径**
   - 查课程名、章名、课时名、文件路径，解决“库里没有一句话说这是第五章 jQuery，但路径里有”的问题。
   - 用文档频率做闸门：`df > 2000` 的泛词直接丢；至少有一个 `df <= 600` 的具体词才让路径通道参与决策。
   - 每个视频最多贡献一条候选，避免同一门课占满名额。

4. **向量通道：保语义**
   - pgvector HNSW，embedding 走 SiliconFlow `BAAI/bge-m3`，1024 维。
   - 查询向量 LRU 256 条 / TTL 1 小时；只缓存 query 向量，不缓存整页检索结果。
   - embedding 客户端按 URL 共享 RPM+TPM 60 秒窗口（默认 300 RPM / 150k TPM）；429 优先 `Retry-After`、否则指数退避 ±20% jitter（1→30s），总尝试 5 次；5xx/408/409/425/网络异常重试，其余 4xx 直接失败；Session 锁只包单次 POST。仍失败抛 `EmbeddingError`，检索降级为纯词法，绝不返回零向量。

5. **并行与融合**
   - 词法、元数据、query embedding 三路固定 3 线程池并行；向量检索等 embedding 完成后再跑。
   - RRF `k=60`，权重 `lexical=0.8 / vector=1.2 / meta=1.5`。
   - 元数据权重最高，因为“整个视频在讲这个”是强证据；但路径只能证明课程对、不能证明片段对，所以后面还要用 rerank 拿正文纠正。

6. **重排与收口**
   - 先试 SiliconFlow cross-encoder rerank（`BAAI/bge-reranker-v2-m3`，默认 300 RPM / 100k TPM，4 次尝试、1→20s 退避、429 读 `Retry-After`、共享冷却）；耗尽/配置错误返回 `None`，再退 LLM listwise rerank。
   - LLM rerank 超时 8 秒，失败返回原序，不能让检索挂掉。
   - `local_only / local_first` 会跳过外部 rerank，避免本地优先时白等外部超时；代价是排序质量下降。
   - 重排前 `dedupe_overlapping()`，同一视频最多 2 条，时间重叠超过阈值的丢掉；重排后再去重一次。
   - 最后过滤整块推广内容，补课程/章/课时/上一节/下一节等 `meta`；`meta` 不参与排序，只给前端和模型当路径上下文。

**面试可以这样收：**

> “我不是单一路向量检索，而是词法保精确、向量保语义、元数据保课程路径，三路 RRF 融合后用 rerank 收口；所有通道都可降级，检索不会因为某一路挂掉而整体 500。”

### 2. 意图识别怎么做的

**一句话：前端规则分流器，按顺序短路，宁可认不出也不认错。**

- 核心在 `configs/prompts/clientPrompts.ts` 的 `detectIntent()`；`frontend/src/lib/intentRouter.ts` 是更早的 search/summary/chat 路由，当前主链路以 `clientPrompts.ts` 为准。
- 先剥口语，再按优先级短路：
  - `note-save`：保存/归档到笔记，优先于“总结”，避免写操作被总结意图吃掉。
  - `interview-question`：页面是面试页时优先；“这题/继续/展开/参考答案/题号/评分点/同类题”都归它；但“怎么学”仍归路径规划。
  - `learning-path`：路径/路线/规划/下一步/先学/怎么学/从哪开始。
  - `course-recommend`：有没有/推荐/找/适合 + 课/视频/教程；用原文判断，避免“有没有好的视频推荐”被剥成“好的视频”。
  - `study-summary`：总结/梳理/回顾/复盘，以及“学得怎么样/掌握多少”。
  - `coding-helper`：代码/报错/bug/写函数/代码块。
  - `question-answer vs knowledge-qa`：有明确技术主题 + 疑问/实现意图，且没有“视频/课程/讲过”这类找库信号，走概念问答；有找库信号走知识库问答。
  - `task-planning`：拆解/计划/安排/todo/待办。
  - `knowledge-qa`：兜底疑问词。
  - 都不命中返回 `null`，保留手动模板/默认聊天，不硬猜。
- 意图不是只给 UI 看，它决定后端 Agent 的**工具权限**：
  - `build_governed_toolset(intent)` 按意图挂不同工具；`question-answer` 是零工具包，避免概念题乱调视频工具。
  - `_needs_video_references()` 决定是否生成视频卡片：课程推荐必给；概念问答给延伸推荐；面试题/知识库问答只有用户明确说“视频/课程/讲过”才给；学习总结、任务拆解不给。
  - 页面上下文 `page_context` 注入 prompt，比如当前题号、当前文章、当前视频、当前笔记；面试页说“这题”才能指到当前题。

**为什么不用 LLM 做意图分类？**

> “主链路要快、可解释、可测试。正则加页面上下文已经覆盖高频路径；LLM 分类会多一次调用、多一层不确定性，还会把‘什么是闭包’这种概念题误判成聊天。”

**要主动说的边界：**

> “意图是前端规则分流，属于产品级快速路由，不是安全边界。办公场景里客户端传上来的意图不能全信，服务端还要按权限和工具白名单再校验一次。”

### 3. 外网/本地出问题怎么切换兜底

**一句话：不是 try/except 一句话，而是错误分类、provider 节流、指数退避/预算、跨通道（或显式单通道）策略、SSE 不重放、降级可观测和前端提示的组合；检索侧 embedding/rerank 还有独立的 RPM/TPM 限流与降级出口。**

**配置模型**

- 两条 OpenAI 兼容通道同时保存在 `app_settings.assistant_runtime_settings`。
- 本地：`host.docker.internal:47832/v1`（Strata 引擎），Qwen4-35B-A3B-Compact；外部：`discovery-api.intern-ai.org.cn/v1`，默认 DeepSeek V4.1 Flash（`deepseek-v4.1-flash-1017`）。
- 每条通道独立保存：超时、最大尝试、首次退避/退避上限、no reasoning、系统提示追加、报错提示、降级提示（支持 `{from}` / `{to}`）。
- 四种策略：`local_first`、`external_first`、`local_only`、`external_only`；2026-12-17 晚生产库实测为 `local_first`（本地优先、外部兜底；`local_only` 版本 `df6b8b05` 保留作断网演示）。聊天/面试出题快捷显式选本地或外部时严格单通道，不跨通道；只有 `auto` 才按 `fallback_order` 兜底。
- 当前值（2026-12-17 生产库）：本地 600s / 2 次；外部 120s / 3 次；退避 1.0→8.0s；两通道 no reasoning=true。

**调用与重试**

- `ProviderRuntime` / `provider_runtime()` 按 provider 读取参数；`resolve_config()` 解析 base/model/key/timeout/thinking/retry。
- `build_chat_model()` 构造 `ChatOpenAI`；**SDK 的 `max_retries` 固定为 0**，重试只由业务层 `call_with_retry` / `call_with_fallback` 控制。
- 这一条是踩坑后的设计：之前 SDK 内层重试 + 业务外层重试叠加，设置页写 2 次实际可能打 4–9 次，面试评估从 75 秒拖到 300 秒以上。
- 错误分类九类：只有 `network / rate_limit / upstream` 可重试；401/403/404、402/额度不足（`insufficient_quota` 文案优先于状态码）、参数错误不重试。
- 429 单独处理：`max(5s, Retry-After, 指数退避)` 计算封顶 30 秒；写入 `ProviderThrottle` 共享冷却时单次封顶 10 秒；支持 `Retry-After` 头与 `try again in Ns`；`budget_s` 超预算不再重试。
- 每个 provider 有节流：外部最小间隔 0.3s、本地串行；429/5xx 整个 provider 一起冷却，避免多请求同时猛撞。
- 检索侧另一套限流：embedding 300 RPM / 150k TPM，rerank 300 RPM / 100k TPM；429 优先 `Retry-After`，无头时指数退避 ±20% jitter；embedding 5 次、rerank 4 次；失败分别降级纯词法 / LLM listwise。

**流式场景**

- 逐通道预建 `provider_models`，缺配置的通道跳过。
- **已经吐 token 后不重放整轮**，只在还没吐字时切通道。
- 前端 SSE `done` 事件返回 `provider` / `degraded_from` / `degraded_notice`，聊天面板显示“主通道失败，这条回答由备用模型生成”+ 通道自定义提示。

**重任务的特殊边界**

- 面试计划/JD 是长结构化输出：本地计划单次 900s / 总预算 930s，JD 600s / 630s，本地 `max_attempts=1`；模拟面试评估本地预算 330s / 1 次尝试；外部按设置 3 次。
- 模型重试耗尽后才走 `interview_plan_jobs` 最多 2 次 job 级重试，每次 20 分钟、重新入队；当前策略 `local_first` 下本地失败会按 `auto` 兜底切外部，显式选本地则不跨通道。
- 修复前本地评估可能等 302/384 秒才 502；现在用功能预算与本地不重试控制边界，面试计划实测 120 分钟 / 20 题 304.1 秒完成。

**历史实测快照（2026-12-13，3070Ti / 48G）**

| 功能 | 外部 DeepSeek | 本地 Qwen4 |
|---|---|---|
| 主站简单对话 | 0.7–1.4s（429 时 12s+） | 2.53s |
| 主站面试题讲解 | 1.43s | 40.37s |
| 笔记 AI 总结 | 1.04s（连续 429 后 20.98s） | 12.96s |
| 面试答案评估 | 13.8–19.9s，score=62 | 45.12s 超时，502（当时本地 45s 超时） |
| 混合检索 | 0.77–1.63s，3 条 | 0.55s，3 条 |

- 双向 SSE 兜底在 12-13 验证过：外部坏地址 → 本地 16.455s，`provider=local`、`degraded_from=external`；本地坏地址 → 外部 1.068s，`provider=external`、`degraded_from=local`。12-17 晚在 RX 7800 XT 上用真实本地/真实外部复验 `call_with_fallback` 两个方向均成功；当前生产策略为 `local_first`（本地优先、外部兜底），显式快捷选型不走跨通道。

**面试可以这样收：**

> “外部优先时本地是离线兜底；本地优先时外部是能力兜底；显式选型则严格单通道，避免偷偷计费。重任务靠独立队列和 900s/930s 预算，同时错误先分类、遵守 Retry-After、每层都有预算和降级出口。”

### 4. 视频的 Trace ID 怎么溯源

**先把四个 ID 分开，面试时最容易被问混：**

| ID | 作用 |
|---|---|
| `request_id` | 一次 HTTP 请求；16 位 hex；响应头 `X-Request-ID`；500 错误体也带 |
| `run_id` / `session_id` | 一轮对话 / 一个会话；落 `AgentRun`，记录 tokens、latency、model、steps |
| Langfuse `trace_id` | 观测链路；`chat_scope` / `job_scope` / `retrieval.hybrid` |
| `AiJob.id` / `video_id` / `segment_id` | 视频任务 / 视频 / 检索块，是业务主键，不是 trace ID |

**一条视频回答的溯源链：**

> HTTP `request_id` → 对话 `run_id/session_id` → Langfuse `trace_id` → `retrieval.hybrid` span → `Hit` 里的 `segment_id/video_id/start_sec/end_sec` → 前端可跳转的视频片段

- `Hit` 含 `segment_id`、`video_id`、`video_title`、`filepath`、`category_id`、`start_sec`、`end_sec`、`text`、`lexical_score`、`vector_score`、`meta_score`、`rerank_score`、`sources`、`meta`。
- Agent 工具调用检索后，`take_search_hits()` 保留模型真正看过的命中；生成回答后不再跑第二次检索，避免“正文引用 A、卡片却是 B”。
- 引用卡片字段：`video_id`、`video_title`、`folder_path`（只给相对层级，不给磁盘路径）、`meta`（课程/章/课时/第 N 节/上一节/下一节）、`start_sec`、`end_sec`、`text` 截断 200 字、`score`。
- 正文里的《视频标题》会反向匹配视频表，生成 `mentioned_videos`，前端把书名号渲染成可点跳转；这是“模型不可能凭空输出 video_id”的补丁。

**如果失败的是视频转写/总结任务：**

> `AiJob.id` → worker `job_scope(job_id=...)` → `job.ai_job` trace → stage/error → `AiJob.video_id` → 具体视频

- worker 没有 HTTP 请求时，用 `job_id` 当 `request_id`。
- `job_scope()` 建根 observation `job.ai_job`，内部阶段再开 `span`。
- `AgentRun` 记对话侧 tokens/延迟；`AgentAction` 记写操作与撤回；`AiJob` 记转写/总结的任务状态、stage、error。

**要主动说的边界：**

> “目前 worker 是独立根 trace，不是靠 W3C `traceparent` 从 HTTP 一路父子传下去；跨进程靠 `job_id` 关联业务，不是完整的分布式链路。视频处理内部的 ffmpeg/Whisper 子阶段也没有全部拆 span。这是个人项目的观测边界，不是企业级全链路。”

### 5. 办公迁移值得借鉴什么

**一句话：P2 可迁移的不是某个页面，而是四层能力：模型接入层、混合检索层、意图/工具治理层、可观测层。**

1. **模型接入层与业务解耦**
   - 不要把 OpenAI/DeepSeek/Qwen 写死在业务里；P2 用 `ProviderRuntime` + `build_chat_model` + `fallback_order` 把“模型是谁”变成配置。
   - 办公常见“内网模型 + 云端模型 + 断网演示”，双通道和四种策略可以直接复用。
   - 每通道独立超时、重试、提示词追加、报错提示、降级提示，这是企业落地很实用的细节。

2. **检索层可复用到企业知识库**
   - 三路召回：词法保精确术语/编号/API 名，向量保跨表述，元数据保部门/项目/文档路径/章节。
   - RRF 融合比调单一分数稳；rerank 作为可选精排，失败可降级。
   - 查询改写和指代消解能救“那个啥，上季度那个报销流程”。
   - 引用必须带 `source id + 文档 id + 章节 + 页码/段落 + 更新时间`；P2 的 `video_id + start/end + meta` 对应办公的 `doc_id + page/paragraph + version`。
   - 权限过滤要放在检索 SQL/向量查询层，不能检索完再前端遮；P2 目前按 `category_ids/video_ids` 过滤，办公要升级为 ACL/租户/密级。

3. **意图—工具—权限闭环**
   - 办公 Agent 最怕“什么工具都挂给模型”。P2 的 `build_governed_toolset(intent)` 是“按意图最小授权”：问答零工具、面试题只挂题库/知识库/视频、写笔记才给写工具。
   - 写操作走 HITL 确认卡 + `run_id` 一次性写许可；办公里的发邮件、改工单、写 CRM 同样应该“先确认后执行”，并留审计。
   - 配额/限流可以防止办公场景被一个用户刷爆成本。

4. **可观测性是办公迁移的硬门槛**
   - `request_id` 让 IT 能查一次请求；`run_id` 让业务能查一轮 Agent；Langfuse trace 让研发能看检索、工具、LLM 的完整链路。
   - token/缓存命中/延迟要落库；办公场景要按部门/用户/模型做成本分摊。
   - fail-open 很重要：观测后端挂了不能影响报销、审批、客服这些主业务。
   - 脱敏和 `capture_content=false` 要默认考虑，办公文档里的 PII、合同、客户信息不能随便进 trace。

5. **部署与产品形态**
   - P2 有 Media / Lite 两套 profile，Lite 是低内存/轻量部署；办公迁移可以对应“总部全量版 + 分支轻量版/边缘版”。
   - Docker Compose + 健康检查 + 独立 worker + Redis/Postgres，是中小企业可落地的轻量架构；但办公要多租户、备份、审计、SSO。
   - SSE 流式 + 前端降级提示，能显著改善“模型慢”时的体验；办公里长文档总结/审批意见生成同样需要流式。
   - 资产文件不要进业务库；P2 的经验是元数据/索引在 Postgres，文件在对象存储。

**要诚实讲的边界：**

- 外部 discovery 网关 429 很密，办公生产不能假设“云端永远可用”，要有队列、退避、熔断和本地/备用模型；P2 现在已有统一错误分类、`Retry-After`、共享冷却与跨通道策略。
- 本地 35B 现在能完成 20 题计划（304.1 秒），但不是高可用集群；当前 `local_first` 下 `auto` 请求本地失败会自动切外部并提示计费，显式选型仍严格单通道；办公里关键长任务仍要接受通道切换/队列重试，不能假装本地和云端等价。
- 本地策略跳过 rerank 会让检索排序退化；办公里如果要求高准确率，重排要么用专用 reranker（SiliconFlow 免费档已有 RPM/TPM 保护与 429 退避），要么接受外部调用成本。
- 多租户权限、数据隔离、审计合规是 P2 个人项目没有完全覆盖的，面试时要主动说“这是个人项目边界，不是企业级已经做完”。

## 出题 Agent 与真实面试线（2026-12-17 增补）

**一句话：出题已经不是“调一次模型”，而是一条带输入理解、上下文、缓存版本、异步任务和归档的 Agent 业务线；真实双机位面试是下一步规划，不是现有能力。**

- **已实现**：`/api/interview/*` 下的 `plan/jd`、`plan/generate`、`plan/jobs*`、`archives*`、`schedules*`；输入理解支持公司/团队地址、岗位、JD、简历、薪资多写法与多岗位融合；428 题题库 + 知识库 + 项目档案 + 可选搜索装配上下文；模型可选本地 Qwen4 或外部 DeepSeek V4.1 Flash，显式单通道、`auto` 走 `local_first`；RQ `interview_plan` 队列 + `interview-worker`，刷新恢复、日志、最多 2 次 job 重试；缓存指纹含用户、规范化输入、提示词、题库版本和模型路由，命中不联网不扣额度；结果自动归档，可接 Mock、安排、复盘。
- **讨论稿（未实施）**：题库 428 题还是 JSON 真源，没有更新时间、分类、引用字段，前端 `limit=400` 已有截断隐患。方案是 PostgreSQL 混合建模：`interview_questions` 主表 + `rubric/follow_ups/tags` JSONB + `interview_question_citations` 引用子表 + 分类轴表；Phase 1 新题区叠加读，Phase 2 幂等迁移，Phase 3 增量向量检索。
- **规划（不是现有能力）**：真实面试需要补简历/邮箱整合与邀约、WebRTC 笔记本 + 手机双机位、实时 ASR、自适应选题状态机、评分校准与低置信度人工复核、录音录像对象存储元数据+URL、授权/留存合规；现有 Mock 就是 Mock，不能包装成生产面试系统。

## 高频追问速答

**Q1：为什么不用纯向量？**

> 纯向量对课程路径、章节编号、API 名、Java/JavaScript 这种精确区分不敏感；纯词法又接不住口语化表达。三路是互补，不是堆技术。

**Q2：RRF 权重怎么定的？**

> 不是网格搜出来的最优解，是按失败样本调的。元数据 1.5 是因为“课程名命中”比“正文偶然出现”更可信；词法 0.8 低于向量 1.2，是因为 ASR 字幕错字多。

**Q3：为什么不用 LLM 做意图分类？**

> 主链路要快、可解释、可测试。规则加页面上下文已经覆盖高频路径；LLM 分类会多一次调用、多一层不确定性，还会把“什么是闭包”误判成聊天。

**Q4：为什么 SDK 不自己重试？**

> SDK 内层重试 + 业务外层重试叠加，实际尝试次数不可见、不可配，还会把一次 75 秒的评估拖到 300 秒以上。重试只能有一个控制面，所以 `max_retries=0`。

**Q5：SSE 已经吐字了，为什么不能重放？**

> 用户已经看到前半段，重放会导致重复内容和计费翻倍。已经吐 token 就只报错或结束，不换通道重来；只有在还没吐字时才切。

**Q6：Trace 是完整分布式链路吗？**

> 不是。同进程内 LangGraph/检索/工具能继承同一 trace；worker 是独立根 trace，靠 `job_id` 关联业务。没有用 W3C `traceparent` 做跨进程父子传递，这是边界。

**Q7：十个 Agent 同时跑会怎样？**

> 本地 provider 串行 + 最小间隔，工具线程池 4 个 worker，RQ 队列有并发上限；没做过 10 路压测，只有 4 路实测数据。面试时不要把“设计上限”说成“压测结论”。

**Q8：成本怎么控？**

> `AgentRun` 落 tokens_in/out、cache hit/miss、latency、provider；外部 Key 只进 `.env` 和数据库，页面掩码。现在有原料，但没有按天/按用户的成本看板和告警，这是下一步。

**Q9：用户连点三次“保存笔记”？**

> 客户端禁用按钮只是体验。服务端每轮最多 1 个写动作，写许可一次性消费，`AgentRun` 状态防重复 resume；三层里任何一层挡住都不会重复写。

**Q10：办公迁移最大的坑是什么？**

> 不是模型，是权限和引用。P2 的检索过滤是 `category_ids/video_ids`，办公要把 ACL/租户/密级前置到检索层，引用要回到文档页码/段落/版本；否则回答越权或无法审计。

**Q11：出题 Agent 为什么值得单讲？**

> 因为它把输入理解、题库/知识库上下文、模型选型、缓存版本、异步任务恢复和结果归档串成了一条可测链路；省一次模型调用只是结果，真正难的是重复生成一致性、失败可恢复、成本可追踪、产出能被 Mock 和复盘继续消费。

**Q12：题库为什么考虑从 JSON 迁到 PostgreSQL？**

> JSON 适合只读快照和 Lite 导出，但管理新题需要 `created_at/updated_at`、分类、引用、草稿/发布状态和并发写入；我倾向 PostgreSQL 主表 + JSONB 存 rubric/followUps + citations 子表 + 分类关系表，按阶段迁移，不一次推翻现有 428 题。这套目前还是讨论稿，没有建表。

**Q13：真实面试什么时候能做？**

> 当前底座已经覆盖出题、Mock 轮次、LLM 评分、转写队列和复盘；但真实面试还差简历/邮箱邀约、双机位 WebRTC、实时 ASR、自适应选题状态机、评分校准和合规留存。我不会把 Mock 说成生产系统，路线是先题库/新题区，再自适应状态机，最后接真实音视频和人工复核。

## 面试前 3 分钟速记

- **业务**：把本地视频课变成可检索、可规划的学习资产；路径步骤绑定真实 `video_ids`。
- **架构**：单体 FastAPI + 单库双用（OLTP + 向量）；Lite 是同代码库裁剪 profile。
- **检索**：词法 + 向量 + 元数据，RRF + rerank；引用回跳 `video_id + start_sec`。
- **意图**：前端规则分流，意图决定工具集与视频卡片；写操作 HITL + 一次性写许可。
- **双 LLM**：外部 DeepSeek / 本地 Qwen4，四条策略 + 快捷选型；错误分类、退避、预算；显式选型严格单通道，SDK 不重试，SSE 已吐字不重放。
- **检索上游**：SiliconFlow embedding / rerank 共享 RPM+TPM 限流、429 退避 + 共享冷却；失败退纯词法 / LLM listwise。
- **观测**：`request_id` → `run_id` → Langfuse trace → `segment_id/video_id`；worker 用 `job_id` 关联。
- **出题 Agent**：输入理解（公司地址/岗位/JD/简历/薪资写法/多岗位融合）→ 428 题+知识库+档案上下文 → 缓存版本指纹 → 本地 Qwen4 / 外部 DeepSeek V4.1 → RQ `interview_plan` + `interview-worker` → 归档接 Mock/安排/复盘。
- **题库与真实面试**：题库建表方案是 PostgreSQL 混合建模讨论稿（未实施，JSON 428 题现状 + `limit=400` 截断隐患）；真实双机位/动态题库/评分校准是规划，不冒充现有能力。
- **评估**：当前规模 40 ORM 模型、20 路由模块、21 工具、62 前端测试文件 / 476 用例；最近后端全量 2026-12-17 晚 228 passed / 2 skipped，12-17 视频链接修复新增后端 5 例、前端 3 例，前端全量 476 通过；检索评估仍是旧版本，不要吹成最新。
- **边界**：外部 429 密、`local_first` 下 `auto` 兜底到外部会按量计费、显式选型仍单通道、检索评估还没到新口径、无多租户 ACL。

## 职责边界

- **我负责**：架构、后端、前端、部署、文档、测试与评估脚本，全部独立完成。
- **我参与**：无外部团队。
- **我没做**：没有真实客户运营、没有线上 SLA、没有多人协作开发流程；不要把这些包装成团队项目。

## 主动暴露的短板

1. 检索评估没跟着架构迁移，最新质量数据缺失。
2. 后端只有 service 级单测，缺 API 级鉴权/越权用例。
3. HITL checkpoint 非持久化，重启靠审计兜底。
4. 没有 token 成本聚合与告警。
5. 硬沙箱没做，现有只是应用层策略约束。
6. 外部网关 429 密；`local_first` 下 `auto` 本地失败会自动切外部并提示计费，显式选型仍单通道；本地/外部是可用性兜底不是等价替换。
7. Trace 没有做跨进程 W3C 传播，worker 是独立根 trace。