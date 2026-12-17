# 配置与阈值调优手册

> 状态：现行（最后校对 2026-12-17。补充：模型退避与上游限流预算、聊天/面试快捷模型选型、硅基流动 embedding / rerank RPM+TPM 与 429 退避；前序 2026-12-16 口径保留）

这份文档沉淀一个项目上线后**反复调整的不是业务逻辑，而是配置和阈值**的经验。重点不是背数字，而是知道有哪些旋钮、旋钮之间怎么互相约束、P2 现在实际设成了什么。

## 一、反复调的东西有哪些

| 类别 | 典型参数 | P2 里的例子 / 位置 | 常见调整信号 |
| --- | --- | --- | --- |
| LLM 调用 | 单次超时、首 token 超时、总耗时预算、max_tokens、上下文裁剪、temperature、重试次数与退避、并发数、通道降级阈值 | `services/llm.py`；`services/interview_plan.py`；`assistant_runtime_settings`；`web_search_mcp.py`（单次 15s / 缓存 600s） | 超时率、p95 延迟、输出被截断、429/限流、本地模型长输出失败 |
| 后台任务与队列 | 单任务 timeout、最大 attempts、重试退避、同用户去重、worker 数量、队列隔离、轮询间隔、流式进度刷新频率/保留长度、stale 判据、对账间隔、结果保留 TTL、历史保留/删除策略 | `interview_plan.py` 的 900s/930s、600s/630s、超全版本地预算 1500s；`interview_plan_jobs.py` 的 30min / 2 次、进度 1.5s/240 字符/24000 字符尾部缓存；前端轮询 2s；`worker.py` 对账 20s；历史列表分页 8 条 | 刷新丢任务、任务卡 running、长任务互相堵塞、重复扣额度、生成中看不到输出、失败无法追溯 |
| 配额与限流 | 每日 AI 次数、按角色配额、单 IP/账号限流、失败退额度、上传大小、字段长度上限 | `quota.py` 的 `ai_daily`；`schemas.py` 简历 12000 字；简历上传 5MB；`interview_plan.py` 的 `_plan_max_tokens()` | 用户反馈额度、费用敏感、接口被刷、上传解析失败 |
| 缓存与数据库 | GET 缓存 TTL、写后失效、对象缓存 L1/L2 容量与 TTL、出题结果缓存 TTL 与失效口径、Redis 过期/淘汰、连接池、SQL 超时、慢查询阈值、分页上限、HNSW 参数 | `apiFetch` 默认 GET 缓存 2.5s，轮询接口显式 `cacheTtlMs: 0`；`api_cache` 档案 GET 30s；`cache_store` L1 256 条/16MB/上限 60s + Redis L2；出题缓存 `INTERVIEW_GENERATION_CACHE_TTL=604800`、联网搜索 600s、画像 300s、题库 600–3600s；检索配置在 `configs/`；`DB_POOL_*` | 轮询看到旧状态、同输入重复生成浪费额度、缓存放旧版本、缓存击穿、慢查询、邻居表膨胀 |
| 检索 / RAG | top_k、候选数、chunk 大小与 overlap、rerank 阈值、RRF 权重、上下文预算、embedding batch/维度、embedding/rerank RPM/TPM 与重试退避 | `docs/retrieval-tuning.md`、`configs/retrieval.yaml`、`docs/architecture/retrieval-metadata-design.md`、`services/upstream_rate_limit.py`（`EMBEDDING_*` / `RERANK_*`） | 答非所问、上下文超长、召回变差、延迟变高、上游 429 |
| 网关与前端 | 前端 fetch/上传超时、nginx `proxy_read_timeout`、请求体上限、轮询重试次数、防抖、自动保存频率 | `infra/nginx.conf`（`/api` 3600s、上传 300s / 50m）；`interviewApi.ts` 提交 60s；`InterviewPlanTab.tsx` 轮询 2s / 失败最多重试 5 次 | 前端先报超时但后台还在跑、大文件上传 413、移动网络抖动 |
| 存储、转写与运维 | whisper 模型与分段、转写并发、缓存清理、缩略图批量、日志轮转、容器内存、备份保留、trace 采样率 | `audio-prep` 的并发/轮询；`thumbnail_worker.py`；`docker-compose.tencent.yml`；`ops/scripts/backup.sh` | 磁盘满、OOM、转写排队、日志噪音、成本 |
| 产品规则 | 面试题数估算、风格权重、每题追问数、JD/简历字符上限、默认简历模板、每日额度 | `interview_plan.py`（basic=4 / scenario=7 / project=6 / advanced=6 / handwrite=10 分钟估算）；`planDefaults.ts` | 用户反馈题量多少、难度、生成时长、额度不够用 |

## 二、P2 当前关键预算（2026-12-17 核对）

### 2.1 LLM 超时分层

| 层 | 当前值 | 说明 / 依据 |
| --- | --- | --- |
| 本地单次调用下限 | `LOCAL_TEST_TIMEOUT_FLOOR_S = 300s` | `services/llm.py:59`；`build_chat_model` 对本地通道取 `max(显式值, local_timeout_s, 300)` |
| 本地通道设置默认 | `local_timeout_s = 600s`（可选 30–1800） | `schemas.py:263`；`database.py` / `admin_settings.py`；生产库已写入 600。**所有走 `build_chat_model` 的本地调用实际至少等 600s**，这是测试阶段有意放宽 |
| 外部通道设置默认 | `external_timeout_s = 120s` | 设置页可调；外部网关 429 时靠重试退避 |
| 面试计划（本地） | 标准：单次 LLM `900s`，总预算 `930s`；超全学习版：分段续写总预算 `1500s`，每批约 `10` 题、最多 `16` 批 / `160` 题保护上限，预算不足时保留已生成题目提前收尾 | `interview_plan.py` 的 `LOCAL_PLAN_TIMEOUT_S/BUDGET_S`、`FULL_PLAN_LOCAL_BUDGET_S`、`FULL_PLAN_MAX_*`；本地标准实测 120 分钟 20 题耗时 304.1s，900s 约 3 倍余量；完整版本地 6×8 题旧实测约 279s，现每批 10 题由 LLM 按 `nextTopics` 推进 |
| 面试 JD（本地） | 单次 LLM `600s`，总预算 `630s` | `interview_plan.py` 的 `LOCAL_JD_TIMEOUT_S/BUDGET_S` |
| 面试计划输出上限 | 标准版：本地 `max(4600, min(12000, 1800 + 题数×420))`；20 题 = 10200。外部 `max(8000, min(16000, 2200 + 题数×540))`；20 题约 13k，且 >10 题自动分段，每段 ≤9000/约 7600。超全学习版按批：本地 `max(7000, min(12000, 2800 + 批题数×720))`（10 题 = 10000）、外部 `max(7000, min(11000, 2200 + 批题数×640))`（10 题 = 8600） | `interview_plan.py` 的 `_plan_max_tokens()` / `_external_chunk_max_tokens()` / `_invoke_full_plan`；外部实测 20 题约 11.7k output tokens，旧 6400 会截断 JSON；超全版追问放宽到 2–6 条后给单批留更足 output 预算，截断仍走单批减半重试 |
| 面试计划外部超时 | 单次调用 `180s`（每段独立计时） | `EXTERNAL_PLAN_TIMEOUT_S`；旧 120s 对 20 题分两段的余量太窄 |
| 本地流式与进度落库 | `streaming=True`；进度每 `1.5s` 或 `240` 字符写库、保留尾部 `24000` 字符缓存；前端只展示尾部 `5000` 字符并标注「仅保留最近片段 / 不是结果截断」 | `interview_plan.py` 本地通道显式开流式；`interview_plan_jobs.py` 的 `INTERVIEW_JOB_PROGRESS_*`；LangChain 构造时显式 `streaming=False` 会让 `.stream()` 退化回 `invoke()`；完整版多批输出会拼接流式预览，所以 24000 是预览缓存上限，不是结果截断 |
| 后台任务 timeout | `30 分钟`（`1800s`） | `interview_plan_jobs.py` 的 `INTERVIEW_JOB_TIMEOUT_SECONDS`；覆盖标准计划 930s 预算 + 检索/入库余量，以及超全学习版 1500s 多批预算；每次尝试各投递一个 RQ job、各自享有 30min timeout，而不是一个 job 包两次尝试 |
| 任务最大尝试 | `2 次` | `INTERVIEW_JOB_MAX_ATTEMPTS`；失败后立即重新入队，退额度只退一次 |
| 前端 / 网关 | 提交任务 POST 60s；状态轮询 GET 2s；日志轮询 3s（仅活跃任务）；nginx `/api` 3600s、上传 300s / 50m | 提交只负责入队，不再等整份计划生成 |
| 面试页助手上下文 | 面试页 `12000` 字符；其他页面 `2200` 字符；前端页面上下文总上限 `12000` 字符 | `chat_agent.py` 的 `_is_interview_page_context` 分支与 `page_context_limit`；`frontend/src/lib/assistantPageContext.ts` 的 `MAX_CONTEXT_CHARS`。20 题生成计划格式化后约 6–7k 字，2200 字会截到前几题并导致“第 N 题”定位失败；`planContext` 只在有生成结果时注入，草稿表单不注入 |

### 2.2 队列与状态（与 `background-tasks.md` 互相对照）

- 状态源是 `interview_plan_jobs` 表；Redis/RQ 只是管道，不作为状态依据。
- 队列 `p2:queue:interview_plan` 由独立 `interview-worker` 消费（`WORKER_QUEUES=interview_plan`、`WORKER_SECONDARY=1`）。
- 提交去重：同一 `user_id + kind` 只允许一个 `queued/running` 任务（部分唯一索引 `uq_interview_plan_jobs_active`）；命中已有任务不重复扣额度。
- 轮询接口 `GET /api/interview/plan/jobs/{id}` 与 `/jobs/latest?kind=plan|jd` 一律带 `user_id` 过滤，非本人任务 404；前端用 `cacheTtlMs: 0` 避开 GET 缓存。
- 恢复：`interview-worker` 启动时 `requeue_stale_interview_jobs()`（Redis 锁 `ivplan:recovery:lock` TTL 120s）；运行期 reconciler 每 20s 对账一次（锁 `ivplan:reconcile:lock`），RQ job 已丢则补投，重试耗尽置 failed 并退额度；恢复动作写 `recovered` 日志。
- 日志：`interview_plan_job_logs` 记录 `submitted / enqueued / enqueue_failed / started / stage / first_output / batch / retry / done / failed / recovered`，按 `job_id + user_id` 建索引；`batch` 事件记录超全学习版每批题数、累计题数、下一批主题数与停止原因。同步写标准 JSON 日志（`extra_fields` 带 `job_id/user_id/event`）。日志失败只降级不打断生成。只记状态与错误摘要，不记 JD/简历正文。
- 历史与删除：`GET /api/interview/plan/jobs` 轻量分页列表（可按 `kind/status` 筛选，不含结果正文），`GET /api/interview/plan/jobs/{id}/logs` 读日志，`DELETE /api/interview/plan/jobs/{id}` 仅删已结束任务并同步删日志（进行中 409）；所有接口带 `user_id` 过滤，跨用户 404。
- 资料档案：`interview_archives` 独立于任务表保存 JD / 生成题库 / 简历，按 `user_id` 隔离；单份内容序列化上限 800KB（JD ≤8000 字、简历 ≤12000 字、题库至少 1 题），同来源任务或同类型同内容哈希去重；列表不返回正文，详情按需加载；生成成功后先归档再落 done。
- 轮询容错：前端轮询失败最多重试到 5 次后清空本地生成态并提示刷新/重新点击恢复，服务端任务仍在后台跑。
- 出题缓存：`submit_interview_job` 在活跃任务去重后先按指纹查缓存，命中不扣额度、不入队，直接返回 `done` 任务并归档；worker 抢单后再查一次，命中则退回提交时扣的额度并置 `quota_refunded=true`，不再调用模型。命中状态写入任务 `cache_hit / reused_from_job_id / prompt_version / result_version`，并写 `cache_hit` 事件日志。
- 统一事件日志：归档创建 / 删除、面试安排新增 / 更新 / 复盘 / 删除、缓存清理写 `system_event_logs`；管理端 `GET /api/admin/event-logs?category=&event=&limit=` 查询，`GET /api/admin/versions` 看所有版本口径。

### 2.3 缓存与版本预算

| 项 | 当前值 / 规则 | 用途 |
| --- | --- | --- |
| `apiFetch` GET 缓存 | 默认 2.5s；`cacheTtlMs: 0` 关闭 | 前端短去重；任务轮询 / 日志轮询显式关闭 |
| `api_cache` | L1 + Redis；命名空间版本失效；档案 GET `ttl=30` | 路由响应缓存；归档写接口后 `bump_api_cache("interview_archives", user_id=...)` |
| `cache_store` L1 | 256 条 / 16MB / 单条 TTL 上限 60s，LRU 淘汰 | 进程内热点；超限记 `evict` |
| `cache_store` L2 | Redis；连接 0.15s / 读 0.2s；失败熔断 20s；单条 ≤ 2MB | 跨进程共享；故障退化为 miss，不抛错 |
| 出题结果缓存 | 开关 `INTERVIEW_GENERATION_CACHE_ENABLED=true`；TTL `INTERVIEW_GENERATION_CACHE_TTL=604800`（7 天） | 同用户同输入复用 JD / 计划结果；key 含用户、规范化输入、提示词 / 结果 / 题库数据版本、模型路由 |
| 联网搜索 MCP | TTL `BAILIAN_MCP_SEARCH_CACHE_TTL=600`；空结果不缓存 | 搜索结果跨进程共享；命中返回 `fromCache: true` |
| 个人画像 | TTL 300s；写入后 `invalidate_profile_cache` 显式失效 | 画像读取降延迟 |
| 题库 / 知识库 | 元信息 3600s、单题 1800s、列表与知识列表 600s、计划题库参考 3600s | 题库 JSON 内容哈希 `data_version()` 进 key，题库文件更新自动失效 |
| 版本口径 | `core/versions.py`：`API/OBJECT_CACHE_SCHEMA=v1`、`EVENT/JOB_LOG_SCHEMA=v1`、提示词 `ip-plan-2026.12.16.1` / `ip-jd-2026.12.16.1`、结果结构 `1` | 缓存 key / 日志行结构 / 出题版本追踪统一入口 |
| 管理接口 | `/api/admin/cache/stats`、`/api/admin/cache/clear`、`/api/admin/versions`、`/api/admin/event-logs` | 管理员查看统计、清缓存（不可恢复）、核对版本与事件 |

### 2.4 模型退避与上游限流预算

完整策略与算法见专项文档 [2026-12-17-model-backoff-strategy.md](../architecture/2026-12-17-model-backoff-strategy.md)，这里只列调参时必须知道的数字。

| 项 | 当前值 / 规则 | 落点 | 调整注意 |
| --- | --- | --- | --- |
| LLM 错误分类 | `network / auth / not_found / rate_limit / quota / upstream / bad_response / config / unknown`；仅 `network / rate_limit / upstream` 可重试 | `services/llm.py` | 余额/配额文案优先于状态码；401/403/404/402/参数错误不重试；SDK 内层 `max_retries=0`，禁止内外重试叠加 |
| LLM provider 节流 | 外部最小间隔 `0.3s`；本地 `serialize=True` 串行；共享冷却单次上限 `10s` | `llm.py` `ProviderThrottle` | 本地 35B 不要开并发；冷却上限与 429 计算上限是两层参数 |
| LLM 尝试与退避 | 本地 2 次 / 外部 3 次（含首次）；普通指数退避 `1.0→8.0s`，无 jitter；429 计算 `max(5s, Retry-After, 指数)` 封顶 `30s` 并写共享冷却；支持 `budget_s` 总预算 | `assistant_runtime_settings` + `llm.py` | 当前生产库实测本地 600s/2 次、外部 120s/3 次、基数 1.0s、上限 8.0s、策略 `local_first`（12-17 晚设定；本地优先、外部兜底）；显式快捷选型严格单通道不跨通道 |
| 业务重试差异 | 聊天按通道设置；面试计划/JD 本地 `max_attempts=1`（计划 900s/预算 930s、JD 600s/630s）；模拟面试评估本地 1 次 / 预算 330s；超全学习版单批 JSON 格式抖动只就地重试当前批一次，不丢前面批次；job 级最多 2 次（30 分钟/次） | `chat_agent.py`、`interview_plan.py`、`interview_ai.py`、`interview_plan_jobs.py` | 模型层成功之前不要叠 job 重试；job 重试是新 RQ job，独立计预算 |
| Embedding 限流 | `EMBEDDING_RPM=300`、`EMBEDDING_TPM=150000`、`EMBEDDING_TIMEOUT_S=120`、`EMBEDDING_MAX_RETRIES=5`、`EMBEDDING_RETRY_BASE_S=1.0`、`EMBEDDING_RETRY_MAX_S=30.0` | `.env` / compose / `database.py` / `upstream_rate_limit.py` | 429 优先 `Retry-After`，无头时指数退避 ±20% jitter；5xx/408/409/425/网络重试，其他 4xx 不重试；Session 锁只包单次 POST |
| Rerank 限流 | `RERANK_RPM=300`、`RERANK_TPM=100000`、`RERANK_TIMEOUT_S=12`、`RERANK_MAX_RETRIES=4`、`RERANK_RETRY_BASE_S=1.0`、`RERANK_RETRY_MAX_S=20.0` | 同上 + `rerank_client.py` | 429 处理同 embedding；耗尽或配置错误返回 `None`，回退 LLM listwise |
| 检索降级 | embedding 抛 `EmbeddingError` → 纯词法检索；rerank `None` → LLM listwise | `hybrid_search.py` | 降级是最终兜底，不要把慢 LLM listwise 当默认路径；观察检索结果里的 `cross_encoder` / `degraded` |
| 每日用量（2026-12-17 实测库 98,473 块） | 全量重灌 50M–56M token ≈ 5.6–6.2 小时（按 150k TPM）；新视频约 14 万 token/天；50–100 搜索/天约 0.5M–1.1M rerank token/天 | `docs/architecture/2026-12-16-siliconflow-rate-limit.md` 第四节 | 官方免费档可能动态限流；客户端上限只是保护线，不是官方承诺 |

## 三、十一条硬经验

1. **预算要对齐，不是单点调大**
   `单次 LLM timeout ≤ 功能总预算 ≤ 队列 job timeout`；`前端超时 ≥ 网关超时 ≥ 后端响应`。之前出现前端报 `local: Request timed out`、后台其实仍在跑，就是各层超时分散写死、没有对齐。
2. **超时和重试要一起算**
   超时必须按「单次 LLM timeout ≤ 功能预算 ≤ 单次队列 job timeout」对齐：当前本地标准计划 900s / 预算 930s、超全学习版多批预算 1500s、RQ job timeout 1800s（30min），JD 为 600s / 630s。每次重试是失败后重新入队的新 RQ job，各自有 30min 上限，所以不要求单个 job timeout 覆盖两次总耗时；但产品侧要把「最多 2 次尝试 + 排队」计入总等待预期（最坏约 61 分钟；超全版正常通常 8–16 分钟）。重试必须配合幂等（任务抢占用 `UPDATE ... WHERE status='queued'`）和一次性退额度（`quota_refunded`）。
3. **分层配置，别散落魔法数**
   全局默认 → 功能级覆盖 → 本地/外部通道覆盖。测试期给本地通道一个下限（300s / 600s）是临时策略，生产应收紧或只对长任务放开，避免简单问答也被拖到几分钟才报错。
4. **调参靠观测，不靠拍脑袋**
   先看 p95 延迟、超时率、重试率、token 用量、排队时长，再决定放大多少。按功能分档：短交互十几秒到几十秒，重生成（JD / 计划 / 转写）走独立队列、分钟到小时级。
5. **max_tokens 要跟输出规模走**
   20 道题的计划固定 3400/4600 token 必然中途截断 JSON，改为按题量线性计算（20 题 10200，上限 12000）后才稳定出结果。
6. **流式开关要显式打开，并验证真实增量**
   LangChain 构造 `ChatOpenAI` 时如果显式传 `streaming=False`，即使调用 `.stream()` 也会退化回非流式 `invoke()`；上游网关（如 Strata 约 300s）会先掐断长非流式请求。必须传 `streaming=True` 并用 mock SSE / 真实短请求验证「请求体 `stream=true` + 收到多个增量块」，不能只看代码调用了 `.stream()`。
7. **长输出任务把中间进度落库，而不是只放进程内存**
   worker 的 `on_delta` 按节流频率（1.5s / 240 字符）写 `progress_text` 尾部窗口，任务完成/失败/重试清空；前端轮询即可显示「正在输出」且刷新不丢。进度字段只用于展示，最终结果仍只以 `result` 为准。
8. **状态变化要留可查的持久化日志，不能只靠容器 stdout**
   提交、入队、开始、阶段切换、首段输出、重试、失败、完成、恢复都要写结构化事件日志（`interview_plan_job_logs` + 标准 JSON 日志），按 `job_id/user_id` 隔离，历史记录页能直接展开查看；日志写失败只降级，不能反过来把主任务打挂。
9. **调大的临时值要记得收回**
   测试期为看生成把计划/队列 timeout 放大到 1800s/40min，验证通过后按实测（304.1s）收敛回 900s/20min，并同步文档，避免长期占用 worker 与掩盖真实超时故障。
10. **缓存 key 必须带版本，命中路径要补退额度**
   出题缓存 key 至少包含用户、规范化输入、提示词版本、结果结构版本、题库数据版本和模型路由指纹；否则改提示词或模型后会复用旧结果。缓存命中分两处：提交时命中不扣额度，worker 抢单后命中要退回提交时已扣的额度并置 `quota_refunded`，同时补写 `cache_hit` 事件日志。模型路由指纹只读调用方传入的 `db` 会话快照与环境变量，不要在建指纹时反查数据库或构建模型客户端。
11. **重试要分层、要能停，降级要有业务出口**
   模型层（`call_with_retry`）、队列层（job 重试）和前端轮询重试各自独立，禁止 SDK 内层再开重试叠乘；每次重试都要受 `budget_s` 与最大尝试次数约束，并优先服从 `Retry-After` / 共享冷却。错误分类必须先于重试（`quota` 与 4xx 快速失败），最终降级要有可用出口：LLM 跨通道按策略且显式选型严格单通道、embedding 退纯词法、rerank 退 LLM listwise。调优前先看 `llm_error_kind`、429 `reason`、`degraded` 日志，再决定调次数还是调限速。

## 四、轮询与刷新类功能的三个专项结论

- **异步长任务不要同步等**：HTTP 请求只做校验 + 入队，返回 202 + `job_id`；重活交给 worker。页面刷新或关闭后按 `job_id` / `latest` 恢复。
- **轮询接口不能被 GET 缓存**：`apiFetch` 默认 2.5s GET 缓存，轮询状态接口必须 `cacheTtlMs: 0`，否则刷新后读到旧状态。
- **页面标签和任务状态都要按用户作用域存**：`userScopedStorage` 存 `p2.interview.plan.v1` 与标签页 `p2.interview.tab.v1`；任务查询接口强制 `user_id` 过滤，避免 A 的刷新恢复拿到 B 的任务。

## 五、上线前检查清单（新增按钮 / 新功能时照抄）

1. 这个功能最慢一次要多久？属于短交互、几十秒同步，还是分钟级后台任务？
2. 超时链是否对齐：LLM / 业务预算 / 队列 timeout / 前端 / nginx？重试后总耗时是否超上限？
3. max_tokens 是否按输出规模计算，是否会被截断？超长输入是否裁剪并记录截断？
4. 是否需要配额？失败退额度是否幂等（只退一次）？重复点击是否去重？
5. 状态存哪里？刷新后从哪个接口恢复？是否按 `user_id` 隔离？轮询接口是否禁缓存？
6. 有没有可观测信号：p95、超时率、重试率、失败原因、队列积压？
7. 参数是否落在配置/设置接口或集中的常量里，文档是否同步（见 `docs/README.md` 索引）？

## 六、相关文档

- 本次超时放宽、队列化与流式修复的完整经过：`docs/interview/2026-12-16-interview-plan-ai.md` 第十至十二节
- 后台任务与 worker 分工：`docs/guides/background-tasks.md`
- 双通道模型与参数版本：`docs/architecture/2026-12-13-dual-llm-runtime.md`、`docs/quality/2026-12-16-local-llm-presets-report.md`
- 模型退避策略总章：`docs/architecture/2026-12-17-model-backoff-strategy.md`
- 硅基流动 embedding / rerank 限流与用量估算：`docs/architecture/2026-12-16-siliconflow-rate-limit.md`
- 数据库迁移口径：`docs/guides/migrations.md`
- 出题缓存、对象缓存、版本口径与事件日志：`docs/architecture/2026-12-16-cache-version-logging.md`