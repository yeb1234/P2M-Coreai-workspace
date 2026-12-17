# 日志：够用就好

> 状态：事实已核实（核对基线 2026-11-16；2026-12-16 新增统一事件日志 `core/event_log.py` 与 `system_event_logs` 表；2026-12-17 补充模型退避 / 上游限流日志字段）

## 一、为什么写两处

- **stdout**：给 `docker logs` 和未来的采集器（Loki/Promtail）用。
- **文件 JSONL**：容器重建后 `docker logs` 就没了，历史全丢；排查「昨天那次 500」只能靠文件。

文件按大小轮转，默认 20MB × 5 份（`backend/app/database.py:47-48`；`observability.py:164-171`）。

### 落盘位置

backend 与 worker 是两个独立进程，各写各的文件（RotatingFileHandler 不是多进程安全的）：

| 进程 | 容器内文件 | 宿主路径 | 依据 |
|---|---|---|---|
| backend | `/data/logs/backend.jsonl` | `./logs/backend.jsonl` | `docker-compose.yml:153-154,234` |
| worker | `/data/logs/worker.jsonl` | `./logs/worker.jsonl` | `docker-compose.yml:289-290,370` |

`LOG_DIR` 不可写时退化成只打 stdout，不抛异常（`observability.py:125-135,172-173`）。

## 二、JSONL 字段

单行 JSON，既能直接 grep，也能被 Loki/ELK 采集（`observability.py:94-122`）：

| 字段 | 含义 |
|---|---|
| `ts` | 本地时间，毫秒 |
| `level` | DEBUG / INFO / WARNING / ERROR / CRITICAL |
| `logger` | Python logger 名 |
| `msg` | 已脱敏的消息 |
| `request_id` | 请求 ID；worker 任务里用 job_id 绑定 |
| `svc` | 进程名（backend / worker） |
| `exc` | 截断后的异常堆栈 |
| 其余 `extra_fields` | 业务附加字段，敏感键整条丢弃 |

每个请求经 `RequestContextMiddleware` 生成 `request_id`，响应头回写 `X-Request-ID`；访问日志记方法、路径、状态码、耗时、客户端 IP，静态资源与 SPA 兜底路由不记（`observability.py:200-243`）。worker 里没有请求上下文，用 `bind_request_id(job_id)` 把同一任务的日志串起来（`observability.py:245-251`）。

### 脱敏两层

1. **按键名**：`extra_fields` 里 `password` / `token` / `secret` / `cookie` 等键直接丢弃（`observability.py:42-45`）。
2. **按内容**：`msg` 和堆栈里的 Bearer、`password=`、`sk-...`、JWT 三段串用正则盖掉（`observability.py:48-69,85-91`）。

## 三、查询历史日志

`scripts/logq.sh` 是薄封装，内部调 `scripts/logq.mjs`，直接读 `./logs/*.jsonl`，不依赖应用进程（`scripts/logq.sh:14-16`）：

```bash
bash scripts/logq.sh errors --since 1h --limit 50
bash scripts/logq.sh tail 30
bash scripts/logq.sh req 8f3a2c1d          # 按 request_id / job_id 拉一次任务的全部日志
bash scripts/logq.sh grep 转写失败
bash scripts/logq.sh path /api/notes
bash scripts/logq.sh stats --since 24h
bash scripts/logq.sh files
```

子命令：`errors` / `tail` / `req` / `grep` / `path` / `stats` / `files`；标志：`--since`（如 `1h`、`30m`、`2d`）、`--limit`、`--json`（`scripts/logq.mjs:5-11,131,145,245`）。没有 node 时可直接 `grep '"level":"ERROR"' logs/backend.jsonl`（`scripts/logq.sh:19-20`）。

## 四、日志静默：成因与正确修法（重要）

### 现象

应用启动时「日志落盘」那行打完，后面所有业务日志全部静默丢弃；不报错、不抛异常，比没有日志更难查。

### 成因

Alembic 在**应用进程内部**跑迁移（`database.py` 的 `ensure_runtime_schema` 调 `command.upgrade`）。如果 Alembic 环境无条件执行 `logging.config.fileConfig(...)`，它会：

1. **把 root logger 的 handler 全部清空**，换成 ini 里配置的新 handler；
2. 默认 `disable_existing_loggers=True`，把启动时已经建好的各业务 logger 一并关掉；
3. root level 被设成 NOTSET。

于是应用自己配好的 stdout / JSONL handler 被冲掉，后续 `logger.info(...)` 找不到可用 handler，静默丢失。

### 当前代码的保护

- `database.py` 在调 `command.upgrade` 之前设 `skip_logging_config=True`（`backend/app/database.py:411` 附近）。
- `alembic/env.py:56-57` 看到这个标记就**提前 return，不跑 `fileConfig`**：应用进程内迁移保留应用自己的日志配置。
- 只有命令行单独跑 `alembic`（没有应用先配日志）时，才走 ini 里的 logging 配置，由调用方不设该标记来区分（`alembic/env.py:54-55`）。

### 正确修法（别走错方向）

- 真要修，是**去掉那条触发 `fileConfig` 的旧配置/旧调用**，让 root handler 不被重置；或在迁移路径上保留 `skip_logging_config` 保护。
- **加 `disable_existing_loggers=False` 是无效修法**：它只控制「配置时要不要禁用已有 logger」，挡不住 root handler 列表被清空、level 被重置；logger 即使没被 disable，也没有 handler 可写。
- 重设 root level 同样绕不开 handler 被清这一步。

### 哪些进程要留意

- 本机 venv、entrypoint 非迁移路径等**没走 Alembic 保护**的进程，一旦引入旧的 `fileConfig` 调用，会复现同样的静默。
- worker 是独立进程，启动时同样调 `setup_from_settings("worker")`（`backend/app/worker.py:55-57`），有独立 `worker.jsonl`。

## 五、容器日志兜底轮转

应用自己有 RotatingFileHandler，但 stdout 同样会被 Docker 落盘；不设上限迟早写满磁盘。compose 里 json-file 驱动统一 `20m × 3`（`docker-compose.yml:126-130,265-269,396-400`）。

## 六、排查入口

- 整站异常先跑 `bash scripts/diagnose.sh`：第 2 段是健康探针最后输出（容器 unhealthy 时唯一还活着的诊断信息），第 8 段列应用日志文件与轮转口径（`scripts/diagnose.sh:37-52,102-109`）。
- 接口 500 但日志没细节：先 `logq.sh errors` 拿异常类型和 `request_id`，再 `logq.sh req <id>` 拉全量。
- 日志口径与服务清单的对应关系见 `docs/operations/docker.md`。

## 七、统一事件日志（2026-12-16 起）

在原有 stdout / JSONL 双通道之上，新增业务事件日志模块 `backend/app/core/event_log.py` 和持久化表 `system_event_logs`（迁移 `f6a7b8c9d0e1`），统一「结构化日志 + 可查询审计事件」的写法。

| 入口 | 作用 |
|---|---|
| `write_log(category, event, level, message, user_id, entity_type, entity_id, detail, span)` | 写标准 JSON 日志（logger `p2.event`），自动带 `category/event/...` 与 `observability.request_id`；返回结构化 record |
| `record_event(..., db=None)` | 先调 `write_log`，再把同一事件写入 `system_event_logs`；传已有 `db` 时在调用方事务内写，不传用独立 `SessionLocal`；写库失败只记 debug，不影响业务 |
| `event_to_dict(row)` | 把 ORM 行转成 API 结构 |

脱敏与截断：`detail` 中键名含 `password / token / secret / api_key / apikey / authorization / cookie` 的值（含嵌套字典）统一替换为 `<redacted>`；列表/标量字符串截断到 500 字符；`message` 最长 2000 字符；敏感键不会被写进库。

`system_event_logs` 字段：`category`、`level`、`event`、`message`、`user_id`（外键 `ON DELETE SET NULL`）、`entity_type`、`entity_id`、`detail(JSONB)`、`request_id`、`schema_version`（`EVENT_LOG_SCHEMA_VERSION=v1`）、`created_at`；索引 `(category, created_at)`、`(entity_type, entity_id, created_at)`、`(user_id, created_at)`。

已接入的事件分类：

- `interview_plan_job`：`interview_plan_job_logs` 的 `submitted / enqueued / enqueue_failed / started / stage / first_output / retry / cache_hit / done / failed / recovered` 通过 `_append_job_log` 同步走 `write_log(persist=False)` + 原任务日志表；纯 JSON 日志 logger 为 `p2.event`。
- `interview_archive`：`archive.created`（非去重的新建档案）、`archive.deleted`。
- `interview_schedule`：`schedule.created / updated / review_saved / deleted`。
- `cache`：`cache.cleared`（管理端清缓存）。

管理端查询（管理员权限）：`GET /api/admin/event-logs?category=&event=&limit=` 按时间倒序返回事件，默认最多 50 条、上限 200 条；`GET /api/admin/versions` 返回所有版本口径。历史数据不要直接改表，排查仍可先用 `logq.sh req <request_id>` 关联 JSONL 日志与事件表里的 `request_id`。

事件日志只存元数据、状态和错误摘要，不存 JD / 简历 / 用户回答正文。

## 八、模型退避与上游限流日志（2026-12-17 起）

模型调用失败、重试、降级统一走标准 JSON 日志，不额外落业务表；面试计划任务里模型失败摘要还会进 `interview_plan_job_logs` 的 `retry / failed` 事件。完整策略见 `docs/architecture/2026-12-17-model-backoff-strategy.md`。

| 来源 | 字段 / 日志形态 | 怎么用 |
| --- | --- | --- |
| LLM 单次尝试（`services/llm.py` `_log_llm_call`） | `llm_provider`、`llm_model`、`llm_attempt`、`llm_ms`、`llm_ok`；失败带 `llm_error_kind`；重试带 `llm_retry` 与 `llm_delay_s` | 先看 `llm_error_kind` 区分 `network / rate_limit / quota / auth / upstream / ...`，再看第几次失败、等了多少秒；`quota` 不要当 429 重试 |
| LLM 跨通道降级（`call_with_fallback`） | `llm_provider`（成功或当前通道）、`llm_degraded_from`、`llm_ms`；失败带 `llm_error_kind` | 看到 `llm_degraded_from` 说明发生了跨通道兜底；配合 `CallMeta.degraded_from / errors` 定位是哪条通道先失败。显式快捷选型严格单通道时不会出现 |
| Embedding（`services/embeddings.py`） | 429 warning：`embedding 被限流 attempt=%s/%s reason=%s retry_after=%s wait=%.2fs`；5xx/网络异常也有 warning；最终失败抛 `EmbeddingError` | `reason=RPM/RPH/RPD/TPM/TPD/IPM/IPD` 说明踩了哪类额度；`wait` 是本次写入共享冷却的退避/`Retry-After` 秒数，下一次 `acquire()` 会等冷却结束；`retry_after=None` 表示上游未给头或 body 可解析值 |
| Reranker（`services/rerank_client.py`） | 429 warning：`rerank 被限流 attempt=%s/%s reason=%s retry_after=%s wait=%.2fs`；耗尽/配置错误 warning：`rerank 调用失败（...），回退到 LLM 重排`；结构异常 warning | 出现“回退到 LLM 重排”说明本次检索走了慢路径；配合检索结果里的 `cross_encoder` / `degraded` 判断是否已恢复 |
| 限流器内部状态 | `SlidingWindowLimiter.stats()`：累计请求数、累计 token、累计等待秒数、被罚次数 | 调试或后续接监控用；当前没有单独管理端页面 |

排查顺序建议：先在 `logs/backend.jsonl` / `logs/worker.jsonl` 搜 `llm_error_kind`、`被限流`、`回退到 LLM 重排`，再用 `scripts/logq.sh req <request_id>` 串起同一次请求；面试计划类任务用 `job_id` 查 `interview_plan_job_logs` 事件与对应 JSON 日志。
