# Backend（FastAPI）

> 状态：现行（最后校对 2026-12-17）

本地视频学习工作台的服务端：API、Agent 链路、检索与记忆、面试计划后台任务队列消费者。与前端、PostgreSQL/pgvector、Redis 一起由 `infra/docker-compose.yml` 编排；本目录只放后端代码。

## 技术栈

| 模块 | 技术 |
| --- | --- |
| Web 框架 | FastAPI 0.115、Uvicorn 0.30.6、Pydantic 2.9 |
| 数据层 | SQLAlchemy 2.0.36、Alembic 1.13.3、psycopg3、pgvector、PostgreSQL 17 |
| 认证 | PyJWT 2.9、httpOnly Cookie、PBKDF2-HMAC-SHA256（600,000 迭代） |
| Agent / LLM | langchain-core 1.x、langchain-openai 1.x、langgraph 1.x（prebuilt `create_react_agent`） |
| 队列 / 缓存 | RQ 1.16、Redis 5 |
| 转写 / 视频 | Faster-Whisper 1.0.3、whisper.cpp、ffmpeg |

## 目录结构

```text
backend/
  app/
    main.py          FastAPI 装配、中间件、异常处理、静态文件挂载
    database.py      引擎 / Session / ensure_runtime_schema / 健康检查
    models.py        41 个 ORM 模型（含 SystemEventLog 统一事件日志表与 InterviewCustomQuestion 新题区表）
    worker.py        RQ SimpleWorker，单可执行入口按 WORKER_QUEUES 消费 ai_jobs / background / interview_plan；带启动恢复与 20s 面试任务对账
    auth.py          密码哈希 / 校验、登录令牌
    routers/         19 个业务路由（前缀见下表）
    services/        78 个服务模块（检索 / 转录 / 记忆 / Agent / 面试 / 缓存 / 模型退避 / 管理）
    agents/          chat_agent、plan_agent、tools、tool_registry/runtime、skills、write_guard
    core/            CSRF、异常处理、观测、统一版本口径 versions.py、事件日志 event_log.py
    data/            内置面试题库 / 知识库 / 项目档案 JSON
  alembic/           迁移版本（15 个 revision，当前 head a7c8d9e0f1a2，链见「数据与迁移」）
  tests/             39 个测试文件
  scripts/           回填 / 建块 / 去重 / 迁移 / 回归脚本（分类见 scripts/README.md）
```

## 路由前缀

| 前缀 | 文件 | 职责 |
| --- | --- | --- |
| `/api/admin` | `admin.py` | 队列管理、缩略图、嵌入覆盖率、后台任务、库管理、缓存统计 `GET /cache/stats`、清缓存 `POST /cache/clear`（API + 对象缓存，写 `cache.cleared`）、版本查询 `GET /versions`、事件日志 `GET /event-logs` |
| `/api/agent-actions` | `agent_actions.py` | Agent 写动作回执、审计与撤回 |
| `/api/ai-jobs` | `ai_jobs.py` | AI 任务中心：列表 / 取消 / 重试 / 批量插队 |
| `/api/asset-registry` | `asset_registry.py` | 配置资产版本库（Git 风格读写） |
| `/api/assistant` | `assistant.py` | 对话 SSE 流式、会话历史、记忆读写 |
| `/api/auth` | `auth.py` | 注册 / 登录 / 登出、Cookie 会话 |
| `/api/calendar-events` | `calendar_events.py` | 日历事件 |
| `/api/categories` | `categories.py` | 课程 / 分类 |
| `/api/interview` | `interview.py` | 面试题库（静态 572 题 = 三线 428 + 三类完整版学习题库 144；另有按账号隔离的个人新题区，`GET/POST /questions` 读写并合并展示）、练习评估、简历文件解析（`/resume/parse`）、AI 面试计划 / JD 任务入队与状态查询、面试安排 `/schedules`（周历联动）与复盘 `/review`、资料档案 |
| `/api/learning` | `learning.py` | 学习路径、学习轨迹、画像 |
| `/api/mcp` | `mcp.py` | MCP HTTP 工具清单与调用 |
| `/api/memory` | `memory_admin.py` | 长期记忆条目管理 |
| `/api/notes` | `notes.py` | 笔记共享 / 私有、笔记 AI |
| `/api/ops` | `ops.py` | 转写控制面：扫描、队列、监控快照 |
| `/api/schedule-items` | `schedule_items.py` | 待办 / 提醒 / 番茄排程 |
| `/api/search` | `search.py` | 混合检索（三路召回 + RRF + 重排） |
| `/api/user-data` | `user_data.py` | 用户档案 KV |
| `/api/videos` | `videos.py` | 视频库、扫描、播放进度、字幕 / 总结 |
| `/api/watch-events` | `watch_events.py` | 观看历史 |

## 服务分组（`services/`）

- **检索**：`hybrid_search`（三路召回 + 加权 RRF）、`lexical`（pg_trgm + ILIKE）、`retrieval_meta`（视频级元数据线索）、`vector_store`（HNSW halfvec）、`embedding_pipeline` / `embeddings` / `chunker`、`query_rewrite`（口语剥离与术语中英互认）、`rerank_client`（cross-encoder，失败退 LLM listwise 重排）、`upstream_rate_limit`（按 URL 共享的 RPM/TPM 60s 滑动窗口、429 原因识别、`Retry-After` 解析、±20% jitter 退避与共享冷却）。
- **转录与产物**：`file_scanner`、`transcribe_whisper`、`subtitle_corrector`、`subtitle_writer`、`write_md`、`thumbnail_worker`、`sprite`、`ffmpeg_audio`、`video_serialization`。
- **AI 任务与后台队列**：`ai_jobs`、`ai_job_tasks`、`ai_job_rules`、`admin_ai_queue`、`rq_client`、`background_tasks`、`background_handlers`、`interview_plan_jobs`（含 `InterviewPlanJobLog` 生成事件日志）、`interview_archives`（JD / 题库 / 简历资料档案）。
- **面试与模型调用**：`interview_bank`（题库加载与筛选）、`interview_custom_questions`（用户个人新题区，表 `interview_questions`）、`interview_plan`（JD / 计划生成、动态 `max_tokens`；本地计划 900s / 预算 930s、JD 600s / 630s；显式本地/外部严格单通道，本地 `max_attempts=1`）、`interview_plan_jobs`（任务表、用户隔离、额度、恢复、持久化事件日志、历史列表/日志查询/删除、出题缓存命中退额度）、`interview_generation_cache`（出题结果指纹与缓存，TTL 默认 7 天）、`interview_archives`（JD / 题库 / 简历资料档案，生成成功自动归档，跨用户隔离）、`interview_schedules`（面试安排/复盘、周历 `schedule_items` 联动与用户隔离）、`resume_parser`（MD/TXT/DOCX/PDF 解析，不落盘）、`llm` / `llm_client`（统一错误分类、ProviderThrottle、`call_with_retry` / `call_with_fallback`、双通道超时与参数版本）、`chat_agent` / `interview_ai` / `note_ai`（按业务选择重试预算与降级策略）、`web_search_mcp`（百炼 WebSearch MCP 联网检索，结果缓存 600s）。
- **缓存**：`api_cache`（GET 响应缓存 + 命名空间版本失效，档案 GET `ttl=30`）、`cache_store`（统一业务对象缓存：L1 进程内 256 条/16MB/TTL 上限 60s + Redis L2，故障 20s 熔断降级，供 `interview_library` / `profile` / `web_search_mcp` / `interview_generation_cache` 使用）。
- **记忆与画像**：`memory`、`memory_extract`、`profile`、`journey`、`learning_context`、`prompts`、`ollama_summarize`。
- **管理与防护**：`admin_health`、`admin_library`、`admin_settings`、`quota`、`rate_limit`。
- **版本与日志（`core/`）**：`versions.py` 集中产品版本（`app_version()`：环境变量 → `frontend/package.json` → `FALLBACK_APP_VERSION`）与缓存 / 日志 / 提示词 / 结果结构版本；`event_log.py` 提供 `write_log`（logger `p2.event`，脱敏截断）与 `record_event`（持久化 `system_event_logs`，失败不影响业务），归档 / 面试安排 / 清缓存已接入。

### 模型退避与上游限流（摘要）

P2 的模型保护分两条独立链路，完整策略见 `docs/architecture/2026-12-17-model-backoff-strategy.md`：

| 链路 | 实现 | 行为概要 | 最终降级 |
| --- | --- | --- | --- |
| LLM 通道 | `services/llm.py`、`chat_agent`、`interview_plan`、`interview_ai`、`note_ai` | 九类错误分类（`network / auth / not_found / rate_limit / quota / upstream / bad_response / config / unknown`）；关闭 SDK 内层重试；外部最小间隔 0.3s、本地串行；默认本地 2 次 / 外部 3 次，指数退避 1.0→8.0s；429 计算 `max(5s, Retry-After, 指数退避)` 封顶 30s，provider 共享冷却单次封顶 10s；支持总预算 `budget_s` | 按 `fallback_order` 切另一通道；聊天/出题快捷显式选 local 或 external 时严格单通道 |
| Embedding / Reranker | `services/upstream_rate_limit.py`、`embeddings.py`、`rerank_client.py` | 进程内按 URL 复用 RPM+TPM 60s 滑动窗口（默认 embedding 300/150k、rerank 300/100k）；429 解析 `Retry-After` 与原因，无头时指数退避 ±20% jitter（embedding 1→30s / rerank 1→20s）并写共享冷却；总尝试 embedding 5 次 / rerank 4 次；其余 4xx 不重试；Session 锁只包单次 POST | embedding 抛 `EmbeddingError` → 纯词法检索；rerank 返回 `None` → LLM listwise |

设置页 `assistant_runtime_settings` 保存每通道超时、尝试次数、退避基数/上限与 `llm_usage_policy`；生产库 2026-12-17 实测为本地 600s/2 次、外部 120s/3 次、基数 1.0s、上限 8.0s、策略 `local_first`（本地优先、外部兜底；`local_only` 保留为参数版本 `df6b8b05`）。实测见 `docs/quality/2026-12-17-local-llm-full-test-7800xt.md`。

## 队列与任务

- RQ 三条队列：`ai_jobs`（转写 / 总结 / 字幕校对 / 缩略图 / 建块向量化）、`background`（轻量后台任务）、`interview_plan`（面试计划 / JD 长任务，`p2:queue:interview_plan`）。
- worker 启动命令：`python -m app.worker`。compose 里起两个容器：`worker`（消费 `ai_jobs` / `background`）与 `interview-worker`（`WORKER_QUEUES=interview_plan`、`WORKER_SECONDARY=1`、`WORKER_NAME=interview-worker`、`WORKER_FORCE_REGISTER=1`、`LOG_FILE_NAME=interview-worker`），避免几小时转写堵住面试任务。
- 任务状态：AI 任务 `queued / running / cancelling / completed / failed / cancelled`；面试计划任务 `queued / running / done / failed`，阶段 `queued → starting → web_search → bank → generating`（可进 `retry_wait`）。
- 重启续跑：启动时 `requeue_interrupted_ai_jobs` 把中断任务重投；运行期列表接口触发 `reconcile_stuck_ai_jobs` 自愈（扫 `queued` + `running`，以 RQ 真实状态为准）。面试计划任务启动时做一次恢复，运行期每 20s 对账（锁 `ivplan:reconcile:lock`）。
- 面试任务硬约束：`INTERVIEW_JOB_MAX_ATTEMPTS=2`、`INTERVIEW_JOB_TIMEOUT_SECONDS=20*60`（每次重试是新的 RQ job，各自享有 20 分钟）、结果 / 失败缓存 TTL 300s / 600s；本地流式生成的实时进度落库在 `progress_text`（1.5s / 240 字符节流，尾部 24000 字符）；最终失败只退一次额度（`quota_refunded`）。机制细节见 `docs/guides/background-tasks.md`，参数预算见 `docs/guides/config-tuning-playbook.md`。
- 出题结果缓存：`INTERVIEW_GENERATION_CACHE_ENABLED=true`、`INTERVIEW_GENERATION_CACHE_TTL=604800`（7 天）。提交接口在活跃任务去重后按「用户 + 规范化输入 + 提示词 / 结果 / 题库数据版本 + 模型路由」查缓存，命中不扣额度不入队、直接建 `done` 任务并归档；worker 抢单后再查，命中退已扣额度并置 `quota_refunded=true`。任务表列 `input_hash / prompt_version / result_version / cache_hit / reused_from_job_id` 与任务事件 `cache_hit` 记录命中来源。

## 数据与迁移

- 主库 PostgreSQL 17 + pgvector，连接串 `DATABASE_URL`（psycopg3）。
- 迁移机制并存，不能写成「已全部迁到 Alembic」：
  - Alembic 15 个 revision（当前 head `a7c8d9e0f1a2`：新增面试个人新题区表 `interview_questions`；前序 `f6a7b8c9d0e1` 为 `interview_plan_jobs` 缓存 / 版本 5 列、`system_event_logs` 与冗余索引清理，`e5f6a7b8c9d0` 为资料档案表；完整链条见 `docs/guides/migrations.md`）。
  - 同时保留 legacy `app/migrations.py` 与 `database.ensure_runtime_schema()`（`create_all` + `ALTER IF NOT EXISTS`）兜底补齐缺表 / 缺列；`_ensure_interview_generation_cache` 幂等补列并确保事件日志索引，接入 `upgrade_postgres` / `upgrade_postgres_lite`。
  - 加表 / 加列的流程见 `docs/guides/migrations.md`。
- 向量：halfvec(1024) HNSW；检索单元为 `content_chunks` 语义块；旧的 `segment_embeddings` 碎片表已移除。

## 环境变量

关键项（完整清单见根目录 `.env.example`）：

| 类别 | 变量 |
| --- | --- |
| 数据库 | `DATABASE_URL`、`POSTGRES_HOST`、`POSTGRES_PORT`、`POSTGRES_DB`、`POSTGRES_USER`、`POSTGRES_PASSWORD`、`DB_POOL_SIZE`、`DB_MAX_OVERFLOW` |
| 队列 | `REDIS_URL`、`WORKER_QUEUES`、`WORKER_SECONDARY`、`WORKER_NAME`、`WORKER_FORCE_REGISTER`、`LOG_FILE_NAME` |
| 安全 | `JWT_SECRET`（长度 ≥ 32）、`JWT_EXPIRE_HOURS`、`CORS_ORIGINS`、`ALLOW_REGISTRATION`、`ADMIN_USERNAMES`、`ENABLE_DOCS`、`COOKIE_SECURE`、`SESSION_COOKIE_NAME`、`COOKIE_SAMESITE` |
| 本地模型 | `OPENAI_BASE_URL` / `OPENAI_API_KEY` / `OPENAI_MODEL`、`OLLAMA_BASE_URL`、`EMBEDDING_BASE_URL` / `EMBEDDING_MODEL` / `EMBEDDING_DIM`；向量限流 `EMBEDDING_RPM`（300）/ `EMBEDDING_TPM`（150000）/ `EMBEDDING_TIMEOUT_S`（120）/ `EMBEDDING_MAX_RETRIES`（5）/ `EMBEDDING_RETRY_BASE_S`（1.0）/ `EMBEDDING_RETRY_MAX_S`（30.0） |
| 外部 LLM | `EXTERNAL_LLM_BASE_URL`、`EXTERNAL_LLM_API_KEY`、`EXTERNAL_LLM_MODEL`、`LLM_USAGE_POLICY`；超时/重试/退避参数以数据库 `assistant_runtime_settings` 为准（本地 600s/2、外部 120s/3、退避 1.0→8.0s） |
| Web 搜索（MCP） | `BAILIAN_MCP_*`（百炼 WebSearch MCP 端点 / 密钥 / 超时；供面试计划联网检索，600s TTL） |
| 缓存 | `INTERVIEW_GENERATION_CACHE_ENABLED`（默认 `true`）、`INTERVIEW_GENERATION_CACHE_TTL`（默认 `604800`）；`BAILIAN_MCP_SEARCH_CACHE_TTL`（默认 `600`）；对象缓存 key 带 `OBJECT_CACHE_SCHEMA_VERSION=v1` |
| 版本 | `P2_APP_VERSION` / `APP_VERSION`（可选，覆盖产品版本；否则读 `frontend/package.json`，容器内回退 `7.7.3`） |
| 重排 | `RERANK_API_URL`、`RERANK_API_KEY`、`RERANK_MODEL`、`RERANK_MIN_SCORE`；限流 `RERANK_RPM`（300）/ `RERANK_TPM`（100000）/ `RERANK_TIMEOUT_S`（12）/ `RERANK_MAX_RETRIES`（4）/ `RERANK_RETRY_BASE_S`（1.0）/ `RERANK_RETRY_MAX_S`（20.0） |
| 转写 | `WHISPER_ENGINE`、`DEFAULT_WHISPER_MODEL`、`WHISPER_COMPUTE_TYPE`、`DEVICE_TYPE`、`SUBTITLE_CORRECTION_*` |

`CORS_ORIGINS`（逗号分隔，禁止 `*`）：`.env.example:74` 现行值为
`http://localhost,http://localhost:12302,http://localhost:12322,http://127.0.0.1,http://127.0.0.1:12302,http://127.0.0.1:12322`。
注意：`docker-compose.yml:205,341` 的内联默认值已与 `.env.example` 同步为 12302 / 12322 六源；`database.py` 的代码回退默认也一致。未显式设置 `CORS_ORIGINS` 时，compose、代码回退、示例文件三处口径相同。

## 运行

主链路在 Docker（编排与端口见根目录 README 与 `docs/guides/run.md`）。backend 容器内部监听 `8000`；宿主回环映射 `127.0.0.1:12402`，对外请求仍经 nginx `/api`。

可选：本地起后端做调试（前置：PG 在 12502、Redis 在 12602 已运行，`.env` 已填）：

```bash
cd backend
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

健康探针：`GET /health`、`GET /ready`。接口文档默认关闭（`ENABLE_DOCS=false`），nginx 同时屏蔽 `/api/docs`。

## 测试与检查

```bash
cd backend
python -m compileall app
python -m pytest tests -q
```

`backend/tests` 共 39 个 `test_*.py` 文件。测试口径分三层：

- 最新完整基线：2026-12-17 晚 RX 7800 XT 隔离测试库（`p2learning_test` + Redis DB 1）+ 本地 Qwen4 / `local_first` 环境 **228 passed / 2 skipped**（当时 35 个文件，早于之后新增的面试新题区、完整版模式、记忆缓存与限流回归用例）。
- v7.7.3 性能收口定向回归：`test_memory_cache_window.py`、`test_video_mentions.py`、`test_upstream_rate_limit.py`、`test_assistant_presets.py`、`test_video_reference_intents.py`、`test_interview_generation_cache.py` 共 **48 passed**（含版本防漂移断言）。
- 测试类型：多数为 service 直连单元断言，部分用 `monkeypatch` / 临时库 fixture；`test_interview_plan_jobs.py`、`test_interview_schedules.py`、`test_interview_archives.py`、`test_interview_custom_questions.py`、`test_interview_plan_full_mode.py`、`test_interview_generation_cache.py`、`test_interview_assistant_context.py` 等已覆盖 API/助手上下文级用例（入队/去重/额度/缓存退额度、用户隔离、日志、安排与复盘、档案、新题区、完整版计划、缓存与版本管理路由）。

后端全量套件包含实时探活/外部依赖用例，耗时受本机模型开关影响；2026-12-17 本轮全量跑到约 27% 未等到结束，因此不宣称全量通过。`pytest` 只在开发 venv 里安装，运行镜像没有；容器内不要用 `scripts/run_unit_tests.py` 代替全量 pytest，它只覆盖 `unittest.TestCase` 和无 fixture 的裸函数。隔离测试库命令见 `docs/guides/testing-workflow.md` 第 3.3 节。

回归脚本：

- `scripts/verify_fixes.py`：验证「修之前会错、修之后对」，不是只看接口 200。
- `scripts/test_multi_user.py`：多用户隔离回归，默认打 `http://localhost`，可传第一个参数指别的环境。

## 安全要点

- 令牌存 httpOnly Cookie（JS 读不到）；`core/csrf.py` 提供 CSRF 防护；密码 PBKDF2-HMAC-SHA256，登录时透明升级存量弱哈希。
- 管理端点校验管理员；笔记、记忆、画像、路径按 `user_id` 隔离。
- 公网部署前必须：`ALLOW_REGISTRATION=false`、换强 `JWT_SECRET`、前置 HTTPS（`COOKIE_SECURE=true`）。
