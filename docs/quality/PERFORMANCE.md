# PERFORMANCE

> 状态：现行（最后校对 2026-12-17）；检索类测量基于 2026-11-16 的 `content_chunks` 60,259 块、`subtitle_segments` 3,593,723 条基线。2026-11-20 当前库为 98,271 块、5,667,374 条，旧检索测量未重跑，延迟与比例结论仅作参考；2026-12-16 追加本地 LLM 与面试计划后台队列实测，以及出题结果缓存 / 统一对象缓存 / 冗余索引清理的结构性收益；2026-12-17 追加硅基流动 embedding / rerank 限流退避与锁粒度优化。

> **用途**：记录有量化结果或结构性收益的性能改动，以及这个项目值得长期盯的指标。
>
> **维护约定**：做完性能优化当天追加一条，必须写「改了什么 / 优化前 / 优化后 / 依据」。
> 没有具体测量值就写结构性描述（「消除了全表扫描」「少一次网络往返」），
> **不要编造毫秒数**。测试方法本身有问题时也要写下来 —— 假数据比没数据更危险。
> 功能变化记 `CHANGELOG.md`，缺陷修复记 `BUGFIXES.md`。

---

## 一、优化记录（时间倒序）

### 2026-12-17

#### v7.7.3：继续收口三项剩余性能热点

- **改了什么**：
  - 前端 keep-alive 加 LRU 上限 `MAX_KEEP_ALIVE_PAGES = 8`（`components/layout/AppLayout.tsx`）：按最近访问顺序保留最近 8 个页面，超出时销毁最久未访问页面；保活页面保持原有挂载顺序，不在切换时移动 DOM；当前页永远保留。
  - 会话列表标题回填批量化（`services/memory.py::backfill_session_titles`）：对标题仍是通用文案的旧会话，用一次窗口函数查询取每个会话首条用户消息，再用一条 Core executemany UPDATE 提交；保留各会话原 `updated_at`，`list_sessions` 不再逐条查询 + 逐条 commit；单会话 `backfill_session_title` 保留兼容。
  - 回答后补充视频引用的 rerank 增加可控预算：`upstream_rate_limit.SlidingWindowLimiter.acquire` 支持可选 `max_wait_s`（超出预算立即返回 `False`、不睡眠不占名额，默认行为不变）；`rerank_client.rerank` 新增 `attempt_limit` / `wait_limit_s`；`hybrid_search` 新增 `allow_llm_rerank` / `rerank_attempt_limit` / `rerank_timeout_s` / `rerank_wait_limit_s` 并透传；`chat_agent.py` 回答后的延伸引用改用单次尝试、3s 超时、0.5s 限流等待、失败保留 RRF 排序（`rerank_mode="skipped"`、`degraded` 记 `rerank`），不降到慢速 LLM listwise。正常 `search_videos` 工具仍走完整重试与 LLM 降级。
- **优化前**：
  - keep-alive 无上限，访问页面越多，隐藏 DOM、定时器和订阅常驻越多；
  - 旧会话标题回填在列表循环里逐条查首条消息、逐条 commit + refresh；
  - 补充引用在 SiliconFlow rerank 429/超时后会重试 4 次（每次最长 12s、退避到 20s，并可能等待共享冷却），失败还会退到约 5s 级的 LLM listwise，最坏把 SSE 收尾拖住几十秒，而它只是回答后的延伸卡片。
- **优化后（结构性收益，未编造毫秒数）**：
  - 长时间浏览 20+ 页面时，隐藏页面数量封顶 8 个；最近使用的页面（含正在轮询的页面）保持原实例，切回旧页面才会重新挂载；
  - 会话列表标题回填从 N 次 SELECT + N 次 commit 降为 1 次首条消息查询 + 1 次批次 UPDATE；
  - 回答后补充引用在 rerank 不可用时最坏约 3.5s（3s 请求超时 + 0.5s 客户端限流等待）就退回 RRF 排序，不再触发多轮退避或 LLM 重排；正常 rerank 成功时仍走 cross-encoder，引用卡片质量口径不变。
- **依据**：`frontend/src/__tests__` 全量 62 文件 / 479 用例通过、`npm run build` 通过；后端定向 26 passed（含新增 `test_acquire_max_wait_returns_false_without_blocking_or_recording`、`test_backfill_session_titles_batches_and_keeps_updated_at`）；后端全量套件含实时探活/外部依赖用例，本轮未等到结束，因此未宣称全量通过。

#### v7.7.2：全量性能审计与低风险热点修复

- **改了什么**：
  - Agent / 后端：`services/memory.py::load_conversation()` 不再每轮对话额外执行 `COUNT(*)`，直接复用 `ChatSession.message_count`；`routers/assistant.py` 的同步 `/chat` 与流式 `/chat/stream` 把 `maybe_compress()` 从响应收尾路径移到后台 2 线程池（同一会话去重，关库由线程内独立 Session 负责），流式入口把返回响应前的 `ensure_session + append_message` 转到 `asyncio.to_thread`，避免数据库/摘要 LLM 阻塞事件循环。
  - 历史消息：`services/video_mentions.py::resolve_mentioned_videos()` 支持 `skip_texts`，`GET /api/assistant/sessions/{id}/messages` 对已保存的 `mentioned_videos` 写法直接跳过，不再每次打开长会话为旧《标题》做 N+1 回表 `ilike` 匹配；新增回归测试验证全部已存写法时零数据库查询。
  - 前端：`components/interview/InterviewPage.tsx` 把书库、知识库、题目抽屉从面试页主 chunk 拆成按需 `React.lazy` chunk，并加 `Suspense` 占位；默认题库仍保持同步首屏。
- **优化前**：
  - 每次聊天构建历史都多一次 `messages COUNT(*)`；长会话超过压缩阈值时，同步调用摘要 LLM（单次最长 20s，本地/外部两路尝试）发生在 SSE `finally` 内，会阻塞整个 FastAPI 事件循环，且用户要等摘要结束才收到流关闭；流式接口返回前的会话创建/用户消息写入也在事件循环线程同步执行。
  - 每次打开会话历史，只要助手消息里含《》，就对该消息的每个《标题》重新查视频表（`ilike` + 最多 300 行候选），即使链接早已随消息持久化。
  - Vite 构建里 `InterviewPage` 约 95.2KB；书库、知识库、题目抽屉被一起打进首屏 chunk，即使用户只看默认题库也要下载并解析。
- **优化后（结构性收益，未编造毫秒数）**：
  - 每轮聊天少一次 `COUNT(*)` 查询；摘要压缩不再占用 SSE 收尾或同步接口响应时间，流式 done 后立即释放连接与事件循环；并发聊天时不会被某个会话的摘要 LLM 调用卡住；后台压缩按会话去重，失败只记日志不影响回答保存。
  - 读取已保存链接的历史消息时跳过重复回表；只有旧消息缺链接时才触发标题匹配，长会话历史打开开销随已存链接数下降。
  - 重新构建后 `InterviewPage` 主 chunk 从约 95.2KB 降到 **39.31KB**（gzip 12.06KB），拆出 `KnowledgeBaseTab` 44.71KB、`QuestionDrawer` 8.36KB、`BookReaderTab` 7.45KB；进入面试页默认题库不再下载/解析这三块代码。
  - 本次同时核对：前端 62 个测试文件 / 479 用例通过；后端定向回归 81 passed（含 1 例新增视频提及跳过查询测试），`npm run build` 通过。
- **未改但值得后续关注（按优先级）**：
  1. `AppLayout` 的 keep-alive 会保留所有访问过的页面，长时间浏览 20+ 页面后隐藏 DOM 与订阅仍常驻内存；可考虑 LRU 上限（例如保留最近 8 个页面），但会改变旧页面回到时是否保留状态，需产品确认。
  2. `GET /api/assistant/sessions` 仍会对标题为「新对话」的单个会话逐条 `backfill_session_title`，首次遇到旧会话时是小规模 N+1，可后续合并预取；日常标题已生成后不再触发。
  3. `chat_agent.py` 回答结束后的补充视频引用在未调用检索工具时仍会跑一轮 `hybrid_search(use_rerank=True)`（外部 rerank 网络往返），它决定引用卡片质量，本次保留；若要进一步压低尾延迟，可改为先返回 `done` 再异步补引用，但需要前端支持引用后到。
- **依据**：`backend/tests/test_memory_cache_window.py`、`backend/tests/test_video_mentions.py`、前端 `npm run build` 输出、`npx vitest run` 全量结果。

#### 硅基流动 embedding / rerank 限流退避与 embedding 锁粒度优化（提交 `aa59ca7`）

- **改了什么**：
  - 新增 `services/upstream_rate_limit.py`：按 API URL 进程内复用 RPM + TPM 双 60 秒滑动窗口；中文 1 字≈1 token、其余 4 字符≈1 token 估算；429 解析 `Retry-After` header（秒/HTTP date）与响应体 `retry_after` / `retry_after_ms` / 中文提示，按 RPM/RPH/RPD/TPM/TPD/IPM/IPD 归类；无 `Retry-After` 时指数退避 ±20% jitter 并写共享冷却。
  - `embeddings.py`：默认 `EMBEDDING_RPM=300 / EMBEDDING_TPM=150000 / 5 次尝试 / 1→30s / 超时 120s`；429、5xx、408/409/425 与网络异常重试，其余 4xx 直接失败；把 Session 锁缩小为只保护单次 POST，不再锁整批回填；失败抛 `EmbeddingError` 由检索降级纯词法。
  - `rerank_client.py`：默认 `RERANK_RPM=300 / RERANK_TPM=100000 / 4 次尝试 / 1→20s / 超时 12s`；共用上述限流与重试；配置错误或耗尽返回 `None`，维持 LLM listwise 降级。
- **优化前**：embedding 对 429 是固定退避且不读 `Retry-After`，连 4xx 也重试；大批量回填时整批持有 Session 锁，实时查询只能排队；rerank 一次 429 就直接放弃回退到更慢的 LLM listwise（5000ms 量级）；没有客户端 RPM/TPM 控频，批量任务和在线检索共享账号免费额度时容易互相打爆。
- **优化后（结构性收益，未编造毫秒数）**：
  - 正常在线检索在客户端 RPM/TPM 保护线内不额外等待；遇到上游 429 时先服从 `Retry-After` / 共享冷却，避免整批无脑重试放大限流；大批量回填只在单次 POST 期间持锁，不再堵死实时查询。
  - rerank 429/5xx 有机会在同一次检索内重试成功，不必立刻掉到 LLM listwise；重试耗尽仍有稳定降级出口。2026-12-17 真实检索验证返回 `cross_encoder`、无降级。
  - 按当前库 98,473 块、约 55.7M 字符估算，全量重灌约 50M–56M token（150k TPM 下约 5.6–6.2 小时）；日常 50–100 次搜索/天 rerank 约 0.5M–1.1M token/天，新增视频约 14 万 token/天，均远低于客户端保护线。
- **依据**：`docs/architecture/2026-12-16-siliconflow-rate-limit.md`、`docs/architecture/2026-12-17-model-backoff-strategy.md`；`backend/tests/test_upstream_rate_limit.py` 14 例通过（窗口等待、429 原因分类与 `Retry-After`、jitter 边界、共享冷却、4xx 不重试、5xx/网络重试耗尽）；镜像重建重启后真实检索校验 `cross_encoder` 正常。

### 2026-12-16

#### 出题结果缓存、统一对象缓存与索引清理（提交 `d5de91f`）

- **改了什么**：
  - 新增 `services/interview_generation_cache.py`：对面试计划 / JD 生成按「用户 + 规范化输入 + 提示词版本 + 结果结构版本 + 题库数据版本 + 模型路由指纹」做结果缓存（默认 TTL 7 天）；提交接口与 worker 抢单后各查一次。提交命中直接写 `done` 任务并归档，不扣额度不入队；worker 命中退回已扣额度并置 `quota_refunded=true`。
  - 新增 `services/cache_store.py` 统一业务对象缓存（L1 进程内 256 条 / 16MB / TTL 上限 60s，L2 Redis，2MB 单条上限，失败 20s 熔断、异常降级为 miss）；原 `interview_library` / `profile` / `web_search_mcp` 三处自建 Redis 客户端或进程内字典统一迁移，并新增计划题库参考检索缓存（3600s）。
  - 迁移 `f6a7b8c9d0e1`：给 `interview_plan_jobs` 补 `input_hash / prompt_version / result_version / cache_hit / reused_from_job_id`；新增 `system_event_logs` 统一事件日志表；删除模型 / 历史库重复索引（主键重复 `index=True`、被唯一 / 复合索引覆盖的单列索引），迁移生产库 `ix_*` 索引 114 → 98。
- **优化前**：同用户重复生成同一岗位 / 同一份简历的 JD 与计划会重新联网搜索、检索题库并调用 LLM，重复消耗模型时间与每日 AI 额度；题库、画像、联网搜索各自维护 Redis 客户端 / 进程内字典，TTL 与降级口径不统一；数据库存在主键重复索引与被复合索引覆盖的单列索引，增加写放大和规划开销；业务事件只有任务表日志或容器 stdout，版本号分散写死。
- **优化后（结构性收益，未编造毫秒数）**：
  - 同输入二次生成直接命中缓存，跳过联网搜索 + 题库检索 + LLM，且不扣 AI 额度；输入 / 提示词 / 题库 / 模型任一项变更自然生成新 key，避免旧结果污染。
  - 对象缓存统一入口，Redis 故障自动熔断并降级，不会拖慢业务；进程内 L1 最多 16MB、256 条，淘汰有统计。
  - 删除 16 个历史重复索引（迁移 `DROP INDEX IF EXISTS` 列出 19 个候选名，线上实际 `ix_*` 减少 16 个），主键与 `user_id` 前缀复合索引覆盖不变；新增 3 个事件日志索引的代价低于清理收益。
- **依据**：`docs/architecture/2026-12-16-cache-version-logging.md`；`backend/tests/test_interview_generation_cache.py` 9 例与定向回归 85 项通过（提交命中不扣额度、worker 命中退额度、版本防漂移、事件脱敏与落库、管理端接口）；生产库 `alembic_version=f6a7b8c9d0e1`，`ix_*` 索引 114 → 98。

#### v7.6.0：面试助手读屏（生成计划上下文）与知识库接入

- **改了什么**：AI 计划页把生成后的题目清单（题号/题型/难度/题干/为什么问/考察点/参考答案/可能追问/原题库编号）写入 `interviewContextStore.planContext` 并随助手请求发送；后端面试页上下文截断从 2200 字提升到 12000 字（其他页面仍 2200 字）；新增只读项目状态工具 `get_project_status`（读取 23 个项目档案 JSON）与登录态个人档案检索工具 `search_my_interview_archives`（按 `user_id` 过滤 SQL 查询，结果限制条数与长度）；面试教练/Lite 能力包升至 1.2.0，单轮工具预算 6 次。
- **优化前**：生成计划 20 题时，题目清单进不了助手；页面上下文 2200 字被截断；问“第二题咋回事”会被反问哪道题或回答页面没打开题目；项目状态只在 `projectProfiles.ts` 前端有，后端助手没有知识来源；个人保存的题库/JD/简历助手无法检索。
- **优化后**：面试页助手可在一次请求内看到整份生成计划并按题号定位；项目题自动带出真实状态与不能吹的边界；个人档案按用户隔离检索，不跨账号泄漏。新增内容只进入页面上下文与只读工具，不新增数据库表或后台常驻任务；20 题计划上下文约 6–7k 字，仍在 12000 字上限内。
- **依据**：`docs/interview/2026-12-16-interview-plan-ai.md` 第十五节；`docs/quality/2026-12-01-assistant-page-context-audit.md` v7.6.0 增补；后端 191 passed / 2 skipped、前端 60 文件 / 459 用例；Playwright 实测问“第二题咋回事”返回当前计划第 2 题（原题库 X-MINE-09），问 P12 项目状态调用 1 次工具并给出真实证据与边界。

#### v7.5.0：面试资料档案（JD / 生成题库 / 考生简历）

- **改了什么**：新增 `interview_archives`（迁移 `e5f6a7b8c9d0`），JD、生成的模拟面试计划（题库）、候选人简历三类独立存档；后台生成成功自动归档 JD/题库（先归档再落 done，避免刷新竞态），上传简历解析成功自动归档；前端「资料档案」面板每类每页 8 份分页加载，详情按需读取，列表不返回完整正文；同内容/同来源任务去重。
- **优化前**：JD/计划只在生成任务历史里，任务删除即不可查；简历只存在浏览器本地表单，换设备或换账号前没有服务端档案；手动改过的 JD/简历无法沉淀为可复用资料。
- **优化后**：资料与生成任务解耦，删除生成历史不丢档案；档案按 `user_id` 隔离，支持载入表单/题库、查看与删除；生产库已回填 9 条历史成功任务的 JD/题库档案。
- **依据**：`docs/interview/2026-12-16-interview-plan-ai.md` 第十四节；后端 188 passed / 2 skipped、前端 60 文件 / 458 用例。

#### v7.4.0：超时收敛 + 生成历史/事件日志

- **改了什么**：按 120 分钟 / 20 题实测 304.1s 把测试阶段放大的超时收敛回正常——本地面试计划单次 900s / 总预算 930s、JD 600s / 630s、RQ job timeout 20 分钟（每次重试重新入队、各自 20 分钟，最多 2 次尝试）；新增 `interview_plan_job_logs`（迁移 `d4e5f6a7b8c9`）记录 10 类事件并双写标准 JSON 日志；新增按用户隔离的历史分页、日志查询与删除接口，前端「生成历史」每页 8 条。
- **优化前**：测试阶段放宽到计划 1800s / JD 1200s / 队列 40 分钟，单次任务异常时长时间占用 worker；生成过程与失败原因只有容器 stdout；刷新后生成过的计划/JD 无法再次查看、复用或删除。
- **优化后**：单次异常最长占用从 40 分钟收敛到 20 分钟（理论上限约减半），同时保留实测耗时的约 3 倍余量；每个任务状态变化可追溯，历史结果可查看/复用/删除。
- **依据**：`docs/interview/2026-12-16-interview-plan-ai.md` 第十三节；`docs/guides/config-tuning-playbook.md`；后端 185 passed / 2 skipped、前端 60 文件 / 457 用例。

#### 面试计划本地模型流式输出（长任务可先看内容、跨过 300s 网关上限）

- **改了什么**：本地通道 `ChatOpenAI` 显式 `streaming=True`，`_local_stream_text` 走 `model.stream()` 收增量；worker 把增量按 1.5s / 240 字符节流写入 `interview_plan_jobs.progress_text`（尾部最多 24000 字符）；前端轮询展示尾部 5000 字符实时预览。计划本地超时 1800s / 预算 1830s，JD 1200s / 1230s，队列 job timeout 40 分钟。
- **优化前**：即使调用 `.stream()`，因构造时 `streaming=False` 仍退化非流式 `invoke()`，Strata 网关约 300s 报 `502 - fetch failed`，120 分钟 / 20 题无法完成，生成期间页面只有阶段文案。
- **优化后实测**（本地 `qwen4-35b-a3b-compact`）：
  - 真实短请求：1.05s 收到首块，5.5s 内 55 个增量块 / 127 字符。
  - 真实 120 分钟 / 20 题：4.9s 首个增量，65s 时 811 块 / 2024 字符，206s 时 2895 块 / 7188 字符，**304.1s 成功完成 20 题**，跨过 300s 无 502、无超时。
- **结构收益**：进度落库后刷新不丢「正在输出」内容；最终结果仍只以 `result` 为准，`progress_text` 在完成/失败/重试时清空。
- **依据**：`docs/interview/2026-12-16-interview-plan-ai.md` 第十二节；测试基线后端 184 passed / 2 skipped、前端 60 文件 / 455 用例（v7.4.0 已更新为 185 passed、60/457，超时收敛为 900s / 600s / 20 分钟，见上一条）。

#### 模拟面试计划改为 RQ 后台队列（长任务与浏览器请求解耦）

- **改了什么**：`POST /api/interview/plan/generate`、`/plan/jd` 从同步等 LLM 返回改为 202 入队 `interview_plan_jobs`，独立 `interview-worker` 消费 `p2:queue:interview_plan`；前端 2s 轮询阶段并支持刷新恢复。
- **优化前**：同步 HTTP 请求占用浏览器连接与 nginx 超时窗口，120 分钟 20 题在本地 Qwen4 下会被 180/220s 截断报 `local: Request timed out`；刷新页面任务与结果全丢。优化后前后端超时放宽（本地计划 900s / 预算 930s、`max_tokens` 20 题=10200）并由 25 分钟队列作业承载（后续同日晚已升级为 1800s / 1830s 与 40 分钟队列作业，见上一条）。
- **优化后实测**（本地 `qwen4-35b-a3b-compact`，`local_only`）：
  - 20 分钟 3 题：提交到 done 共 **66s**（3s 内进入 running/generating）。
  - 120 分钟约 20 题：**296s** 完成，输出 **19 题**，`attempts=1`；生成期间刷新页面后恢复显示同一任务，完成后页面自动渲染结果。
  - JD 单次空载 34–36s；本机并发下 171.6s 仍可完成（见 `docs/interview/2026-12-16-interview-plan-ai.md` 第八节）。
- **结构收益**：长任务不占同步 HTTP/nginx 连接，刷新或关页不丢；独立队列避免被几小时的转写任务堵塞。
- **依据**：`dda9ec7`、`e5cde73`；详细经过见 `docs/interview/2026-12-16-interview-plan-ai.md` 第十、十一节；参数清单见 `docs/guides/config-tuning-playbook.md`。

### 2026-11-16

#### 检索质量：新增视频级元数据通道（用 100~200ms 换准确率）

- **改了什么**：新增 `app/services/retrieval_meta.py` 与 `lexical.meta_search`，
  让路径 / 课程名 / 章 / 课时参与召回，与词法、向量三路一起进 RRF；
  重排时把路径线索拼在正文前，作为 cross-encoder 的判断依据。
  路径只作**视频级先验**，每个视频最多贡献一条候选，不挤占内容召回名额。
- **优化前**：向量只对 `content_chunks.text` 编码、词法只 `ILIKE` 字幕正文，
  路径与标题完全没进检索。两个实测失效样例：
  - 「黑马前端 jQuery 第五章」top-5 全是黑马 8.0 的 ajax 登录页，
    库内 117 个 jQuery 视频一条没召回；
  - 「什么是 GC 算法」top-5 全是 AIGC 噪声，真正的《3、什么是GC算法》没出现
    （ASR 把 GC 听成 JC，正文写的是「什么是JC算法」，只匹配正文必然漏）。
- **优化后**：三个典型查询 top-1 全部修正 ——
  jQuery 第五章 →《05-Jquery对象》；jQuery 动画 →《02-获取位置》rerank 0.987；
  GC 算法 →《3、什么是GC算法》rerank 0.821。**零重建索引**，复用已有语义块向量。
- **成本**：每次检索 +100~200ms。
  - 测量条件：全库 14,327 个视频 / 60,259 个语义块 / 8,785 个已索引视频（截至 2026-11-16），
    单机 `p2-siteyeb-postgres-1` + 本机 LM Studio 的 bge-m3，串行执行，未做并发压测。
  - 其中 df（文档频率）统计在词已缓存时消失：进程内缓存、写入后 10 分钟过期、
    上限 512 条；命中缓存时该次 77~90ms（df 部分为 0），
    进程重启或缓存过期后首次遇到该词 +70~95ms/批（该次合计 170~300ms）。
- **不要这么做**：把路径拼进每个块的向量。实测同一视频 45 个块，
  块间两两余弦均值从 0.612 涨到 0.778（+27%），视频越长段内区分度被稀释得越厉害。
  路径是视频级信号，只能当先验，不能当块特征。
- **回退**：`RETRIEVAL_META_ENABLED=0` 可完全回到原行为（进程启动时读取，
  需重启 backend/worker），已实测逐条结果一致。
- **依据**：`b519494`；设计稿 `docs/architecture/retrieval-metadata-design.md`。
- **边界**：接口已返回 `meta`（课程 / 章 / 第 N 节 / 上下节），
  但前端与对话引用卡片尚未消费 —— 用户界面还看不到这些线索。
  注：对话引用卡片 2026-11-16 起由 `FEATURES.chatVideoReferences` 开关关闭（默认 `false`），
  代码保留、后端仍生成 references；改回 `true` 重建前端即恢复。

#### 口语化查询改写（规则层）

- **改了什么**：新增 `app/services/query_rewrite.py`，三路召回前先剥掉口语前缀、
  意图词（「帮我找一下」「我想学」），并做术语中英扩展（GC ↔ 垃圾回收、
  DOM ↔ 文档对象模型）。只删不改写，可关。
- **优化前**：「前端那个做网页交互的东西」top-3 是
  《5_深度搜索_主智能体》/《AG大模型全栈实践班》/《03-什么是DOM》。
- **优化后**：top-3 变成《14、事件模型2》/《15、事件模型3》/《05-DOMContentLoaded》。
- **为什么不用 LLM 改写**：检索在主链路上，调一次 LLM 要 1~2 秒；
  规则层是纯字符串处理（<1ms）。LLM 改写留到有缓存和异步再说。
- **依据**：`b519494`。

#### 前端首屏传输量 1166KB → 12KB

- **改了什么**：`sounds.ts` 的 `preloadAll()` 原来会把 15 个环境音全部预加载，
  改为只预加载当前选中的那一个，其余等用户真的切换时再加载。
  同时把 `vite.config.ts` 的 `emptyOutDir` 从 `false` 改为 `true`。
- **优化前**：64 个请求 / 1166KB，其中 audio 15 个 / 1147KB（占 98%），
  `dist/assets` 累积 839 个历史构建文件（同一个页面有 44 个 hash 版本）。
- **优化后**：38 个请求 / 12KB，音频请求 0；`dist/assets` 46 个文件 / 1.3MB。
- **依据**：`ff9f4a5`；测量脚本 `scripts/perf-check.cjs`（Playwright，读
  `performance.getEntriesByType('resource')` 的 `transferSize`）。
- **教训**：第一次测「登录 + 进工作台」得到 5549ms，差点当成性能问题，
  实际是脚本里写死 `waitForTimeout(5500)`；改成 `waitForFunction` 等真实信号后是 340ms。

#### 重排器从 LLM listwise 换成语义 cross-encoder

- **改了什么**：把「20 个候选拼进 prompt 让 LLM 排序」换成
  `BAAI/bge-reranker-v2-m3`（硅基流动），LLM listwise 保留为 API 失败时的降级路径。
- **优化前**：5000ms，概率性输出，分数只能排序不能当阈值。
- **优化后**：484ms；确定性输出；相关 0.99 / 无关 0.00002，分数差距足够卡阈值。
- **依据**：`f7ae429`。

#### 缩略图吞吐 40 张/分钟 → 269 张/分钟

- **改了什么**：扫描器原来是固定「每 5 分钟扫一次、每次 200 个」，
  改成自适应 —— 这轮扫满了就 10 秒后接着投，排空了才回 5 分钟；
  给在途队列加 `MAX_INFLIGHT=400` 上限，防止投递快于处理导致内存膨胀。
- **优化前**：40 张/分钟（4 个线程实际能吃 120–800 张/分钟，瓶颈在扫描器不给活干），
  22,175 个缺缩略图的视频要跑约 9 小时。
- **优化后**：269 张/分钟（6.7 倍）。
- **依据**：`c16231b`；同时修掉「失败无限重试」——损坏文件每轮重试一次。
- **教训**：第一次改错，判据用「这一轮投递数量 >= 200」，但投递数会被并发上限截断，
  池子满时恒为 0，结果「一分钟 0 张」。改成看「这轮 SQL 是否扫满」（`_last_scan_full`）。

#### 画像聚合下推 SQL，LLM 压缩移出事务

- **改了什么**：`recompute_profile` 原来 `db.query(WatchEvent).filter(...).all()`
  把全部事件捞进 Python 再 sum/groupby；改成 8 条带 `GROUP BY` / `DISTINCT` 的聚合查询。
  `_hour_histogram` 改 `GROUP BY EXTRACT(hour)`。`maybe_compress` 的 LLM 调用
  （timeout 20s）从事务里移出。
- **优化前**：心跳 30 秒一条，重度用户一年几十万行全表读入内存；
  该函数在每次聊天、每次路径规划、每个 agent 工具调用里都会跑。
  压缩时 20 秒的连接一直 idle in transaction，持有快照、挡 vacuum、DDL 排队。
- **优化后**：数据量不再随用户历史线性增长；长事务窗口消失。
- **依据**：`e8e447c`。改后用线上库核对 6 个指标，除 `notes_count`
  （8770 → 0，是修掉口径错误的结果）外全部一致。

#### 删除碎片向量表（3.5GB）

- **改了什么**：删 `segment_embeddings`（716,107 行 / 3.5GB）、碎片向量回填脚本、
  碎片检索路径、`retrieval_source` 开关和 `/api/search/stats` 端点。
- **优化前**：库总大小约 6GB，且两条检索路径调参方向相反（块模式关相似度、阈值 0.04；
  碎片模式保留相似度、阈值 0.12），线上行为取决于一个配置项。
- **优化后**：库 2.49GB；代码净减约 420 行。
- **依据**：`ceb83ee`。删表前后同一组 4 个查询的命中 id 与分数完全一致 —— 证明删的是冗余。

#### 建块向量化接入流水线（消除人工回填）

- **改了什么**：转写完成后自动触发建块 + 向量化，worker 启动与自适应扫描（10s/5min）兜底，
  用「`chunk_indexed_at` + 块时间 vs 字幕时间」两层判断做续跑。
- **优化前**：没有任何代码在转写完成后建块，新转写的视频在检索里搜不到，
  日志里什么都没有；存量靠人工跑脚本。
- **优化后**：新内容自动进入索引，进程被杀后可续跑，不会重复计算或冲掉已算好的向量。
- **依据**：`6ad7750`。

#### 前端切 TAB 不再重建页面

- **改了什么**：`<Routes>` 换成 keep-alive：只挂载访问过的页面，切走时 `display:none`，
  每个页面记住并恢复滚动位置。
- **优化前**：每次切 TAB 组件卸载重挂，滚动位置归零、展开面板收起、输入清空，
  并触发一轮数据拉取。
- **优化后**：切回不重建、不重复请求；页面内的计时器与轮询也能跨页面继续跑。
- **依据**：`0d0332f`（未做请求数对比，属于结构性收益）。

### 2026-11-15

#### SQLite → PostgreSQL + pgvector（HNSW）

- **改了什么**：换 PG 17 + pgvector 0.8.7；HNSW（halfvec, m=16）取代暴力 KNN；
  `pg_trgm` GIN 取代 FTS5；向量写入改 `COPY` 批量。
- **优化前**：SQLite 库 15GB，其中 14GB 是 319 万条无效向量（查询模型与建库模型不同，
  距离恒为 1.35），vec0 无 ANN 索引，KNN 全表扫描 26 秒；FTS5 的 unicode61
  分词对中文完全失效，三个中文查询全部零命中。
- **优化后**：KNN 6–25ms；中文模糊检索 3–32ms；库 15GB → 1.77GB；
  语义检索分数 0.35 → 0.55–0.83。
- **依据**：`2ce0523`。

#### 检索单元从 9 字碎片改成语义块（约 565 字）

- **改了什么**：359 万条字幕按句末标点切成 60,257 块（目标 400 字、上限 600、重叠 60）。
- **优化前**：平均 9 字的字幕片段，65.3% 少于 10 字；
  向量编码由字面重叠决定，RRF 在噪声上融合，rerank 面对 180 字截断的碎片无法判断相关性。
- **优化后**：压缩比 59.6:1；向量回填量从 186 万降到 6 万，耗时从约 6 小时降到约 12 分钟
  （结构性收益：需要计算的单元少了 30 倍）。
- **依据**：`8d86e49`、`670e5e2`。

#### 块模式词法查询：相似度匹配 → 关键词 ILIKE

- **改了什么**：块模式放弃 `text % query`（trgm 相似度），改成抽中文关键词走 `ILIKE`。
  必须用 `ILIKE` 而不是 `lower(text) LIKE`，否则 `gin_trgm_ops` 索引失效。
- **优化前**：为召回把阈值压到 0.04，GIN 返回几万行候选，单次查询 1.2 秒
  （单独 EXPLAIN 只要 8ms，慢在候选爆炸）。
- **优化后**：FastAPI 那条从 741ms 降到 16ms；整体词法 0–740ms。
- **依据**：`65ce544`。

#### 词法长句短路 + embedding 预热

- **改了什么**：查询超过 8 字且含技术术语时跳过整句 trgm 相似度，只走 `ILIKE`；
  启动时后台预热 bge-m3（LM Studio 首次加载约 2 秒）。
- **优化前**：「RRF 融合重排怎么做」1136ms、「Promise 链式调用」1202ms；
  第一个查询凭空慢 2 秒。
- **优化后**：171ms / 157ms；首查不再多 2 秒。
- **依据**：`aee1ef3`。这类长句的整句 trgm 命中本来就不进前列，属于纯浪费。

#### 播放埋点批量写入 + 统计聚合下推

- **改了什么**：前端 15 秒心跳改为批量上报，后端一次事务写入；
  `get_recent_activity` 从「取最近 200 条明细再求和」改成 SQL 聚合。
- **优化前**：逐条 POST 会让 2 小时视频产生 480 次请求和 480 次 commit；
  「近 7 天」实际只覆盖不到一天，报出 44 分钟（真实 338 分钟）。
- **优化后**：一次请求写一批；统计口径正确且不随明细条数失真。
- **依据**：`f74587e`。

#### 大表统计信息与 Redis 内存上限

- **改了什么**：给 `subtitle_segments`（359 万行）等三张大表设更积极的 autovacuum
  参数（`analyze_scale_factor=0.02`、`threshold=1000`）并立即 ANALYZE；
  Redis 设 `maxmemory 256mb` + `noeviction`。
- **优化前**：`last_analyze` 为 NULL、`n_live_tup` 显示 0，规划器以为表是空的；
  Redis 无上限，RQ 堆任务时会吃光宿主机内存。
- **优化后**：中文模糊检索走 `Bitmap Index Scan on ix_subtitle_segments_text_trgm`；
  ANALYZE 359 万行仅 274ms，成本可忽略。
- **依据**：`157a42c`。不用 LRU 淘汰是刻意的：队列任务被悄悄丢掉比写入失败更糟。

#### 转写真正跑上 GPU

- **改了什么**：compose 透传 `WHISPER_*` / `DEVICE_TYPE`，挂载模型缓存；
  Dockerfile 在 CUDA 模式下把 nvidia 的 `lib` 目录写入 `ld.so.conf.d` 并 ldconfig；
  模型改走 ModelScope 镜像。
- **优化前**：实际一直跑 faster-whisper + small + int8 + CPU（配置里写的 large-v3
  从来没进过容器）。
- **优化后**：同一段 50 秒中英混合音频，large-v3 + CUDA 6.34s（7.9x 实时）；
  whisper.cpp + Vulkan 13.4s（3.7x 实时）。第二次 6.34s ≈ 首次 6.71s，确认模型缓存常驻。
- **依据**：`b0ded7e`。

#### 缩略图补齐改线程池

- **改了什么**：新增 `thumbnail_worker.py`：固定 4 线程 `ThreadPoolExecutor`
  + `_inflight` 去重 + 每 5 分钟自动扫描，替换「每 20 秒生成 1 个」的后台循环
  和「每次请求起一个 daemon 线程」的 rescan。
- **优化前**：一小时最多 180 张，两万多条视频要跑 160 小时；
  两个 rescan 请求并发时同一 video_id 被两个线程同时写文件 + commit（竞态）。
- **优化后**：4 个 ffmpeg 真并行（subprocess 等待时释放 GIL），自动补齐无需人工 rescan。
- **依据**：`be7b6b9`；吞吐的进一步优化见 `c16231b`（40 → 269 张/分钟）。

#### 去重脚本的 14327 次全表自连接

- **改了什么**：`watch_history` 去重 SQL 原来在组循环里，14327 组 = 14327 次全表自连接；
  移到循环外只跑一次。
- **依据**：`1283035`（未记录耗时，属于结构性收益）。

## 二、关键指标与观测方法

只列项目里真实存在的入口。所有命令默认在项目根目录执行。

### 1. 服务可用性与事务健康

- **入口**：`GET /health`、`GET /ready`
- **看什么**：
  - `/health` 的 `transactions` 段：`level`、`idle_in_transaction`、
    `longest_idle_tx_sec`、`blocked_queries`、`longest_blocked_sec`、`warnings`。
    判定阈值在 `backend/app/database.py`：长事务 ≥ 60s 或等锁 ≥ 30s 记 `warn`。
  - `/ready` 的 `checks`：`database`、`vectors`（`chunks` / `embedded` / `coverage`）、
    `embedding_model`、`llm`、`transactions`；返回 503 表示检索链路不齐。
- **为什么单独盯事务**：长事务不报错、不超时、不打日志，只会让 `ALTER TABLE` /
  `CREATE INDEX` 无声排队 —— 曾经把迁移卡了 12 分 30 秒，整站 502。
- **容器 unhealthy 时**：`docker inspect -f '{{range .State.Health.Log}}...' p2-siteyeb-backend-1`
  能看到探针最后一次输出（应用日志可能一个字都没有）。容器名由 compose 生成，
  可用 `docker compose ps` 核对实际名字。
- **一键诊断**：`bash scripts/diagnose.sh`（只读）。四段：容器状态、探针最后输出、
  PG 长事务/锁等待、Redis worker 注册。

### 2. 向量覆盖率与索引进度

- **入口**：`GET /api/admin/embeddings/status`
- **看什么**：`videos_with_subtitles`、`videos_indexed`、`videos_pending`、
  `chunks`、`chunks_missing_vectors`、`vector_coverage`。
- **正常值**：`videos_pending` 应长期为 0（worker 每 5 分钟自动扫）；
  `vector_coverage` 接近 1.0。
- **手动兜底**：`POST /api/admin/embeddings/scan`、`POST /api/admin/embeddings/reindex/{video_id}`。
- **相关任务**：`GET /api/admin/background-tasks/stats` 返回
  `{queued, running, done, failed}`；重启后看 queued + running 判断有没有任务被漏掉。

### 3. 转写吞吐与任务失败率

- **入口**：`GET /api/ai-jobs`（管理员）、`GET /api/admin/ai-jobs/queue`；
  前端 AI 任务中心显示的倍速（Nx）。
- **表字段**：`ai_jobs.status`（queued / running / cancelling / completed / failed / cancelled）、
  `created_at`、`started_at`、`updated_at`（没有单独的 finished_at，终态时间用 `updated_at`）。
- **每日成功/失败比**：

```sql
SELECT date_trunc('day', created_at) AS day,
       count(*) FILTER (WHERE status = 'completed') AS completed,
       count(*) FILTER (WHERE status = 'failed')    AS failed,
       count(*) FILTER (WHERE status = 'cancelled') AS cancelled
FROM ai_jobs
WHERE created_at > now() - interval '7 days'
GROUP BY 1 ORDER BY 1 DESC;
```

- **转写速率**：`(updated_at - started_at)` 为单任务耗时，配合 `videos.duration`
  可算实时倍率；同一模型下倍率明显下降，先查是不是退回了 CPU
  （`ai_jobs.whisper_model` / `device_type` / `compute_type` 三个字段可核对）。
- **典型异常**：`status=queued` 但 Redis 里没有活跃 job（worker 被重启时会这样）。
  `/api/ai-jobs` 轮询会触发 `reconcile_stuck_ai_jobs` 自愈；
  也可手动 `POST /api/admin/ai-jobs/recover-stuck`。

### 4. 检索延迟与检索质量

- **延迟**：`logs/backend.jsonl` 里 access 日志带 `path` 和 `ms`，
  可筛 `/api/search/hybrid`、`/api/assistant/chat/stream`。
  接口文档已关闭（`/api/docs` 返回 404），只能从日志看。
- **质量**：`bash scripts/eval-retrieval.sh` 跑 8 条固定查询
  （含一条「红烧肉怎么做」应返回空），输出 top3 供人工判断。
  改动检索参数前后各跑一次，对比命中内容而不是只看分数。
- **不要用的指标**：向量余弦绝对值。bge-m3 把中文相似度压在 0.4–0.6，
  无关 0.487–0.545 / 相关 0.579–0.590，差 0.03–0.08，阈值设 0.55 误杀一半、
  设 0.5 挡不住。要卡阈值只能用 cross-encoder 的分数。

### 5. 缩略图补齐进度

- **入口**：`GET /api/admin/thumbnails/status`（`inflight` = 排队 + 正在生成）。
- **失败封顶**：`videos.thumbnail_attempts` 到 3 就放弃，`thumbnail_failed_at` 记录时间。
  放弃后需手动触发：`POST /api/admin/thumbnails/retry/{video_id}` 或
  `POST /api/admin/thumbnails/retry-failed`（典型场景：视频盘重新挂载后整批重试）。
- **判据**：如果 `inflight` 长期不降、`thumbnail` 仍为空，先确认
  `resolve_media_path()` 能把 DB 里的路径映射到容器内实际路径。

### 6. 前端首屏体积

- **脚本**：`node scripts/perf-check.cjs`（Playwright + `performance.getEntriesByType('resource')`）。
- **看什么**：请求总数、`transferSize` 总和、按 `initiatorType` 分组的数量
  （重点看 `audio`，历史上它占了 98%）。
- **基线**：38 个请求 / 12KB / 音频 0 个（`ff9f4a5` 之后）。
  若音频请求数突然变成 15，说明预加载逻辑又被接回挂载流程。

### 7. 错误率与慢请求

- **日志位置**：`logs/backend.jsonl`、`logs/worker.jsonl`（JSONL，按大小轮转）。
  字段：`ts`、`level`、`logger`、`msg`、`request_id`、`svc`；
  access 日志额外带 `method` / `path` / `status` / `ms` / `client`。
- **查询**：

```bash
bash scripts/logq.sh stats --since 24h     # 按级别统计
bash scripts/logq.sh errors --since 1h     # 最近的 ERROR/CRITICAL
bash scripts/logq.sh req 8f3a2c1d          # 按 request_id 串起一次请求的全部日志
bash scripts/logq.sh path /api/notes       # 按路径筛
```

- **worker 的 request_id**：转写任务用 `job_id` 当 request_id，
  grep 一个 id 就能看完整条任务链路。
- **脱敏**：日志里的密码 / 令牌会被正则盖掉，排障时不要把原始请求体贴进 issue。

### 8. 回归与隔离检查

- **全项目检查**：`bash scripts/full-check.sh`（容器健康、公共接口、鉴权边界、
  安全头、数据库结构、Redis 配置、检索链路、前端资源；输出 PASS/WARN/FAIL 计数）。
- **多用户隔离**：`python backend/scripts/test_multi_user.py`（宿主机跑；
  默认打 `http://localhost`（80 nginx 入口），可传第一个参数指别的环境。
  backend 容器内 8000 映射到宿主回环 `127.0.0.1:12402`；脚本不要写 `127.0.0.1:8000`）。
- **修复项针对性验证**：`backend/scripts/verify_fixes.py`（验证「修之前会错、修之后对」，
  不是只看接口 200）。

---

## 附录：已知瓶颈（未修，本轮不动）

记录在此是为了让下一个改检索的人不用重新测一遍。以下问题**本轮未修**，
不属于本版收益，不要当成已解决的优化项引用。

- **不足 3 字符的关键词绕过 pg_trgm 索引，退化为全表扫描**（60,259 行，截至 2026-11-16）。
  - 触发条件：查询里出现不足 3 个字符的关键词（`算法`、`闭包`、`gc`）。
    `vue`（3 字符）、`组件通信`（4 字符）、`jQuery` 都能走 GIN 索引，不慢。
  - 实测（EXPLAIN，同一张表、同样用 `ILIKE '%词%'`）：`算法`（2 字符）
    走 Seq Scan、rows removed 59,185，**369ms**；`组件通信`（4 字符）
    走 Bitmap Heap Scan（GIN），**2ms**。原因：pg_trgm 的 GIN 索引要求
    模式里至少 3 个字符才能抽出 trigram。
  - 端到端 `timings.lexical_ms`（全库）：`什么是 GC 算法` 868~1048ms
    （`什么是` 47 + `算法` 350~380 + `gc` 300，三个条件 OR 叠加）；
    `闭包是什么` 455~470ms；`Vue 组件通信` 80~125ms（单词查询本身 2~6ms，
    慢在连接往返）；`黑马前端 jQuery 第五章` 32~65ms。
  - 注意：`函数返回另一个函数` 的 `lexical_ms` 是 **0**，不是慢查询 ——
    其中文串有 9 个字，超过 `extract_cjk_terms` 的 `max_len=8` 被整体丢弃，
    词法通道根本没查库。**不要把它当成全表扫描的例子引用。**
  - 状态：未修，本轮不动；修法与三种备选方案见
    `docs/architecture/retrieval-metadata-design.md` §7.1。
