# 出题缓存、统一对象缓存、版本口径与事件日志（2026-12-16，提交 `d5de91f`）

> 状态：现行（2026-12-16 实现并部署；迁移 `f6a7b8c9d0e1` 已应用到生产库；2026-12-17 补记：`modelRoute` 已纳入快捷选型的 `llmProvider / llmModel` 覆盖）

本轮解决四个工程问题：出题（面试计划 / JD）重复生成浪费模型与搜索调用；题库 / 画像 / 联网搜索各自维护缓存客户端；数据库存在重复索引与日志表缺失；版本号和日志格式散落。

---

## 1. 统一对象缓存 `services/cache_store.py`

与 `services/api_cache.py` 分工，不互相替代：

| 层 | 模块 | 管什么 | 失效方式 |
| --- | --- | --- | --- |
| HTTP 响应缓存 | `api_cache.py` | `@cached_api` 装饰的 GET 路由，L1 + Redis，防击穿锁 | 写接口 `bump_api_cache(namespace, user_id=...)` 递增命名空间版本 |
| 业务对象缓存 | `cache_store.py` | 题库列表 / 单题 / 检索、个人画像、联网搜索、出题结果 | key 带 `OBJECT_CACHE_SCHEMA_VERSION` + 数据版本 / 提示词版本；显式 `forget(key)`；管理端 `clear_all()` |

`cache_store` 接口：

| 函数 | 说明 |
| --- | --- |
| `cache_key(namespace, *parts, version="")` | `p2:obj:v1:{namespace}:{sha256[:24]}`，schema 版本 + version + JSON 规范化参数共同决定 key |
| `lookup(key)` | 返回 `(hit, value)`；先 L1 再 Redis L2 |
| `put(key, value, ttl)` | JSON 序列化；单条 ≤ 2MB；`ttl <= 0` 跳过 |
| `remember(key, builder, ttl, label=...)` | 读穿缓存：命中直接返回，未命中调 `builder()` 后写入 |
| `forget(key)` | 同时删 L1 与 Redis |
| `clear_local()` / `clear_all()` | 清本进程 L1 / 清全量对象缓存 |
| `stats()` / `reset_stats()` | 返回 `l1_hit/l2_hit/miss/set/skip/evict/error` 与 L1 条目数 |

容量与降级：

- L1：进程内 `OrderedDict`，最多 256 条 / 16MB，单条 L1 TTL 上限 60s（L2 仍保留完整 TTL），超限按 LRU 淘汰并记 `evict`。
- L2：Redis 懒加载，连接超时 0.15s / 读超时 0.2s；失败后熔断 20s 直接当 miss，不阻塞业务。
- 任何缓存读写异常都只降级为 miss / 跳过并记 `error`，不向上抛错。
- 已迁移的旧实现：`interview_library.py`（去自建 Redis 客户端与前缀）、`profile.py`（去自建 Redis 客户端，key 带 userId + version，TTL 300s）、`web_search_mcp.py`（去进程内 `_CACHE` 字典，跨进程共享，key 含 query/count/url/tool，TTL 取 `BAILIAN_MCP_SEARCH_CACHE_TTL=600`，空结果不缓存，命中仍返回 `fromCache: true`）。

---

## 2. 出题结果缓存 `services/interview_generation_cache.py`

### 2.1 指纹组成

`build_fingerprint(kind, payload, user_id, runtime=...)` 生成 `GenerationFingerprint`：

- `kind`：`plan` / `jd`，两种缓存隔离；
- `userId`：严格按用户隔离，不跨账号复用；
- 规范化 payload：
  - JD：`company / role / salary / extra`；
  - 计划：`company / role / salary / jd / resume / durationMinutes / styles`，文本做去首尾空白与压缩连续空白、保留段落换行；`styles` 归一化并**排序**（顺序不影响语义）；复用 `interview_plan.normalize_styles / MAX_JD_CHARS / MAX_RESUME_CHARS` 口径；
- `promptVersion`：`INTERVIEW_PLAN_PROMPT_VERSION` / `INTERVIEW_JD_PROMPT_VERSION`（当前 `ip-plan-2026.12.16.1` / `ip-jd-2026.12.16.1`）；
- `resultVersion`：`INTERVIEW_RESULT_SCHEMA_VERSION=1`；
- `bankVersion`：`interview_library.data_version()`（题库 / 知识库内容哈希，仅 plan 计入，题库文件改动自动失效）；
- `modelRoute`：当前模型路由指纹（策略 + 各通道 `model/base_url`，以及快捷选型传入的 `llmProvider / llmModel` 覆盖；不含 API Key）；
- `inputHash` 与最终 `cacheKey`：`cache_key("interview_generation:{kind}", user_id, normalized, promptVersion, resultVersion, bankVersion, modelRoute)`。

模型路由指纹只读调用方传入的 `runtime_settings` 快照与环境变量，不反查数据库或构建模型客户端：提交任务与 worker 都用当前 `db` 会话调用 `load_runtime_settings_snapshot(db)` 读 `app_settings.assistant_runtime_settings`，读不到则回落到环境变量。这样提交不会被数据库连接拖慢，也避免测试 / 离线环境因为额外建连卡住。

### 2.2 缓存内容与 TTL

- 写入结构：`{result, sourceJobId, createdAt, kind, promptVersion, resultVersion, bankVersion, modelRoute}`；
- 开关与 TTL：`settings.interview_generation_cache_enabled`（默认 `True`）、`settings.interview_generation_cache_ttl`（默认 `7 * 24 * 3600`，7 天）；
- 仅生成成功的结果写缓存；缓存写入失败不影响任务完成。

### 2.3 命中路径

| 时机 | 行为 |
| --- | --- |
| 提交接口 `submit_interview_job`（提交去重之后） | 命中缓存：**不扣 AI 额度**、不入队，直接写入一条 `status=done / stage=done / cache_hit=true / reused_from_job_id=来源任务` 的任务记录，结果取缓存内容，自动归档（plan→`bank`，jd→`jd`），写 `cache_hit` + `done` 任务日志并记 `cacheHit/reusedFromJobId/promptVersion/resultVersion`。缓存任务落库失败则回滚并继续正常扣额入队路径。 |
| worker `run_interview_plan_job`（抢单后） | 再次计算指纹查缓存（覆盖「提交后排队期间其他任务已生成同结果」）：命中则 `_finish_job_from_cache`，归档、置 done/cache 标记、若提交时扣过额度则退回并置 `quota_refunded=true`、写 `cache_hit` + `done` 日志，不再调模型。 |
| 未命中 | 正常扣额度、入队、worker 调 `generate_plan/generate_jd`；成功后写缓存，`done` 日志带版本与 `cached` 标记。 |

### 2.4 前端与任务字段

- `InterviewPlanJob` 新增列：`input_hash VARCHAR(64)`、`prompt_version VARCHAR(48)`、`result_version VARCHAR(24)`、`cache_hit BOOLEAN NOT NULL default false`、`reused_from_job_id VARCHAR(64)`。
- 任务详情与历史列表项新增 `cacheHit / reusedFromJobId / promptVersion / resultVersion`；`quota_refunded=true` 时不再注入 quota 快照。
- 前端 `InterviewPlanTab`：提交返回 `status === 'done'` 时立即调用 `applyPlanJob / applyJdJob`（不走轮询），并提示「已复用上次生成结果（共 N 道题），未重新调用模型、未消耗 AI 额度」或 JD 对应文案。
- 任务日志事件新增 `cache_hit`（标签「命中缓存」）。

---

## 3. 缓存接口与配置速查

| 项 | 位置 / 值 |
| --- | --- |
| 对象缓存 schema 版本 | `OBJECT_CACHE_SCHEMA_VERSION=v1`（`app/core/versions.py`） |
| API 缓存 schema 版本 | `API_CACHE_SCHEMA_VERSION=v1` |
| 出题缓存开关 | `INTERVIEW_GENERATION_CACHE_ENABLED=true` |
| 出题缓存 TTL | `INTERVIEW_GENERATION_CACHE_TTL=604800` |
| 联网搜索缓存 TTL | `BAILIAN_MCP_SEARCH_CACHE_TTL=600` |
| 题库数据版本 | 题库 JSON 内容哈希，文件变化自动使旧 key 失效 |
| 模型路由变化 | `assistant_runtime_settings` 中模型 / 地址 / `llm_usage_policy` 变化会得到新指纹 |
| 缓存统计 | `GET /api/admin/cache/stats`：`api_cache` 原有统计 + `object_cache` 字段 |
| 清缓存 | `POST /api/admin/cache/clear`（管理员）：同时清 API 缓存与对象缓存，返回 `{ok, objectKeysDeleted}` 并写 `cache.cleared` 事件 |
| 归档 GET 缓存 | `GET /api/interview/archives` 与详情 `@cached_api("interview_archives", ttl=30)`；创建 / 删除后 `bump_api_cache("interview_archives", user_id=...)` |

---

## 4. 数据库结构与迁移

迁移：`backend/alembic/versions/2026_12_16_2210-f6a7b8c9d0e1_generation_cache_logs_indexes.py`（revision `f6a7b8c9d0e1`，`down_revision=e5f6a7b8c9d0`），已应用到生产库。

### 4.1 `interview_plan_jobs` 新列

`input_hash`、`prompt_version`、`result_version`、`cache_hit`（默认 false）、`reused_from_job_id`。

### 4.2 新增 `system_event_logs`

| 列 | 说明 |
| --- | --- |
| `id` | 主键 |
| `category` | 事件分类，如 `interview_archive`、`interview_schedule`、`cache` |
| `level` | `info/warning/error` |
| `event` | 事件名，如 `archive.created`、`schedule.updated`、`cache.cleared` |
| `message` | 摘要，最长 2000 字 |
| `user_id` | 外键 `users.id`，`ON DELETE SET NULL` |
| `entity_type` / `entity_id` | 实体类型与 ID |
| `detail` | JSONB，敏感键脱敏后存储 |
| `request_id` | 当前请求 trace id（可空） |
| `schema_version` | `EVENT_LOG_SCHEMA_VERSION=v1` |
| `created_at` | 创建时间 |

索引：`(category, created_at)`、`(entity_type, entity_id, created_at)`、`(user_id, created_at)`。

### 4.3 冗余索引清理

- 清理 ORM 模型里 11 处 `primary_key=True, index=True` 产生的重复主键索引；移除已被复合 / 唯一索引覆盖的单列 `index=True`（`AssetRepository.slug`、`InterviewPlanJob.user_id`、`InterviewArchive.user_id`、`InterviewAttempt.user_id` / `created_at`、`InterviewCardState.user_id`、`InterviewQuestionReport.user_id` / `question_id`）。
- 迁移中 `DROP INDEX IF EXISTS` 清理 19 个历史重复索引名（含 `ix_categories_id`、`ix_watch_history_id`、`ix_ai_jobs_id`、`ix_app_settings_key`、`ix_notes_id`、`ix_chat_sessions_id`、`ix_chat_messages_id`、`ix_users_id`、`ix_user_data_id`、`ix_schedule_items_id`、`ix_calendar_events_id`、`ix_asset_repositories_slug` 及上述面试表单列索引）。
- 生产库迁移前 `ix_*` 索引 114 个，迁移后 98 个；所有被删单列索引均已核对由主键、唯一约束或复合索引覆盖（`app_settings.key`、`asset_repositories.slug` 由唯一约束索引覆盖；档案 / 任务 / 报告表均以 `user_id` 开头的复合索引覆盖）。
- `app/migrations.py` 新增 `_ensure_interview_generation_cache(conn)` 幂等补列 + 确保事件日志索引，接入 `upgrade_postgres_lite` 与 `upgrade_postgres`，保证不跑 Alembic 的轻量启动路径也能补齐。

---

## 5. 版本口径统一 `app/core/versions.py`

| 常量 / 函数 | 现行值 / 规则 |
| --- | --- |
| `FALLBACK_APP_VERSION` | `7.6.1`，与 `frontend/package.json` 同步（新增防漂移测试校验两者一致） |
| `app_version()` | 优先 `P2_APP_VERSION` / `APP_VERSION` 环境变量，其次读 `frontend/package.json`（仓库内），容器内读不到时回退 `FALLBACK_APP_VERSION` |
| `API_CACHE_SCHEMA_VERSION` | `v1` |
| `OBJECT_CACHE_SCHEMA_VERSION` | `v1` |
| `EVENT_LOG_SCHEMA_VERSION` | `v1` |
| `JOB_LOG_SCHEMA_VERSION` | `v1` |
| `INTERVIEW_PLAN_PROMPT_VERSION` | `ip-plan-2026.12.16.1` |
| `INTERVIEW_JD_PROMPT_VERSION` | `ip-jd-2026.12.16.1` |
| `INTERVIEW_RESULT_SCHEMA_VERSION` | `1` |
| `version_payload()` | 汇总上述版本，供 `/api/admin/versions` 返回 |

- FastAPI `title/version`、`/health`、`/api/ops/health` 全部改读 `app_version()`；线上 `/health` 已返回 `"version":"7.6.1"`。

---

## 6. 日志体系统一

### 6.1 统一事件日志 `app/core/event_log.py`

- `write_log(category, event, ...)`：写标准 JSON 日志（logger `p2.event`），带 `category/event/entity_type/entity_id/user_id/detail` 与 `observability.request_id` 上下文；`detail` 中敏感键（`password/token/secret/api_key/apikey/authorization/cookie`，大小写不敏感、含嵌套字典）替换为 `<redacted>`，字符串截断到 500 字符。
- `record_event(..., db=None)`：先写标准日志，再尝试持久化 `system_event_logs`；传已有 `db` 会话时在调用方事务内落库（便于测试 SQLite）；不传则用独立 `SessionLocal`。写库失败只记 debug，不影响主业务。
- `event_to_dict()`：把 `SystemEventLog` 转为 API 返回结构。

### 6.2 已接入事件

| 分类 | 事件 | 触发点 |
| --- | --- | --- |
| `interview_plan_job` | `submitted / enqueued / enqueue_failed / started / stage / first_output / retry / cache_hit / done / failed / recovered` | `interview_plan_jobs` 任务日志（同时写 `interview_plan_job_logs`，`write_log(persist=False)` + 原表） |
| `interview_archive` | `archive.created` / `archive.deleted` | `interview_archives.create_archive`（非去重重）与 `delete_archive_for_user` |
| `interview_schedule` | `schedule.created / updated / review_saved / deleted` | `interview_schedules` 成功路径 |
| `cache` | `cache.cleared` | `POST /api/admin/cache/clear` |

### 6.3 管理接口

- `GET /api/admin/versions`：返回 `version_payload()`。
- `GET /api/admin/event-logs?category=&event=&limit=`：按时间倒序查询 `system_event_logs`，默认最多 50 条、上限 200 条，返回 `{items, total?}`（字段含 `id/category/level/event/message/userId/entityType/entityId/detail/requestId/schemaVersion/createdAt`）。
- 上述接口均在 `/api/admin` 路由下，受管理员权限保护。

---

## 7. 验证与部署

| 项 | 结果 |
| --- | --- |
| 后端定向回归 | 85 项通过：`test_interview_plan_jobs.py`、`test_interview_library.py`、`test_api_cache.py`（33）+ 档案 / 安排 / 计划 / 助手上下文 / 管理健康 / ops / LLM 缓存 / 检索缓存 / 记忆缓存（43）+ 新增 `test_interview_generation_cache.py`（9） |
| 新增测试覆盖 | `cache_store` 读写 / TTL / 统计 / 不缓存超限；出题指纹规范化、风格顺序无关、用户隔离、模型路由隔离、提示词版本隔离；提交缓存命中不扣额度 / 不入队 / 自动归档 / 日志 `cache_hit, done`；worker 缓存命中退额度 / 不调用生成；版本与 `package.json` 防漂移；事件日志脱敏与落库；管理端 `/versions`、`/event-logs`；运行时设置快照读取 |
| 前端 | `npm run build` 通过；面试相关 Vitest `interviewPlan / interviewPlanQueue / interviewScheduleTab` 22 项通过 |
| 迁移与线上 | `alembic upgrade head` 已应用到生产库，`alembic_version=f6a7b8c9d0e1`；`interview_plan_jobs` 新列、`system_event_logs` 及索引存在；`ix_*` 索引 114→98；`backend / worker / interview-worker` 新镜像重建部署；`/health` 返回 `version=7.6.1` |
| 全量测试说明 | 全量后端套件本次未跑完（跑到约 35% 手动停止，耗时较长）；本轮涉及的模块与新增 9 项测试均已单独通过 |

---

## 8. 后续扩展注意

- 新增业务对象缓存统一用 `cache_store.cache_key / remember / lookup / put`，key 必须带 `version`（schema + 数据 / 提示词版本）；不要再新建模块级 Redis 客户端或进程内字典。
- 新增出题类型时在 `interview_generation_cache._normalize_payload` 与 `versions.py` 补对应 `promptVersion`；输入字段变化才会自动切 key。
- 升级产品版本需同时修改 `frontend/package.json` 与 `versions.FALLBACK_APP_VERSION`，测试会校验两者一致；镜像内读不到 `package.json` 时使用回退值。
- 运行时模型配置变更（`assistant_runtime_settings`）会通过 `modelRoute` 自动使出题缓存失效；若手动改模型配置页但未走保存接口，需清缓存或等待 TTL。
- 需要清全部缓存时调用 `POST /api/admin/cache/clear`（会同时清对象缓存与 API 缓存）；它不删除 `system_event_logs` 与任务日志。