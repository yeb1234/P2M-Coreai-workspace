# 后台任务与队列

> 状态：事实已核实（2026-12-16 复核；新增面试计划 / JD 后台任务与独立 `interview-worker`，原有两套机制仍并存；同日晚补充出题缓存命中 / 退额度与统一事件日志）

## 一、三套后台机制，别混在一起

| | AI 转写队列 | 通用后台任务 | 面试计划 / JD 队列 |
|---|---|---|---|
| 数据表 | `ai_jobs` | `background_tasks` | `interview_plan_jobs` + `interview_plan_job_logs`（任务事件日志）+ `interview_archives`（JD / 题库 / 简历资料档案）；跨模块事件写 `system_event_logs` |
| RQ 队列 | `ai_jobs` | `background` | `p2:queue:interview_plan`（`interview_plan`） |
| 触发 | 前端任务中心 / 批量转写 | 转写完成后自动投递、定时扫描兜底、管理接口手动触发 | 面试计划页点击「AI 生成 JD」/「生成模拟面试计划」 |
| 状态机 | `queued / running / cancelling / completed / failed / cancelled` | `queued / running / done / failed` | `queued / running / done / failed / cancelled`，另有 `stage`：`queued / starting / web_search / bank / generating / retry_wait / done / failed` |
| 重试 / 超时 | 见 `services/ai_jobs.py`（转写 4h） | `MAX_ATTEMPTS=3`、`TASK_TIMEOUT_SECONDS=1800` | `INTERVIEW_JOB_MAX_ATTEMPTS=2`、`INTERVIEW_JOB_TIMEOUT_SECONDS=20*60`（单次本地计划 900s / 预算 930s，JD 600s / 630s） |
| 状态恢复 | worker 启动 `requeue_interrupted_ai_jobs` + 列表接口 `reconcile_stuck_ai_jobs` | worker 启动 `requeue_stale_tasks` + 运行期 `reconcile_background_tasks` | `interview-worker` 启动 `requeue_stale_interview_jobs` + 每 20s `reconcile_interview_plan_jobs` |
| 用户隔离 | 按任务所属用户 / 管理员列表 | 全局 `(kind,target_id)` 去重，无独立用户字段 | 强制 `user_id` 过滤；同 `user_id + kind` 仅一个活跃任务（部分唯一索引）；出题结果缓存也按 `user_id` 隔离 |
| 前端入口 | 前端 AI 任务中心（`useAiJobCenter` / `VideoAiJobCenter`），轮询 `GET /api/ai-jobs`（管理员） | 无独立任务中心；进度经 `/api/admin/embeddings/*`、`/api/admin/thumbnails/*` 查看 | 面试页「AI 面试计划」：提交拿 `job_id`，2s 轮询 `GET /api/interview/plan/jobs/{id}`，刷新按 `/jobs/latest` 恢复；缓存命中直接 `status=done` 时立即展示结果并提示复用；「生成历史」可筛选、查看结果、复用参数、展开生成日志与二次确认删除 |

依据：`backend/app/services/rq_client.py`、`routers/interview.py`、`services/interview_plan_jobs.py`、`services/background_tasks.py`、`frontend/src/components/interview/InterviewPlanTab.tsx`、`hooks/useAiJobCenter.ts`。

## 二、worker 进程

- 主 worker：compose 服务 `worker`，启动命令 `python -m app.worker`，消费 `queues=[ai_jobs, background]`（`WORKER_QUEUES` 默认值）。backend 侧 `AI_WORKER_EMBEDDED=false`，不内嵌第二个消费者。
- 面试专用 worker：compose 服务 `interview-worker`，`extends: worker`，覆盖 `WORKER_QUEUES=interview_plan`、`WORKER_SECONDARY=1`、`WORKER_NAME=interview-worker`、`WORKER_FORCE_REGISTER=1`、`LOG_FILE_NAME=interview-worker`。它与转写任务物理隔离：转写可能跑几小时，不能堵住等本地 LLM 的 3~15 分钟面试计划；反过来也不占转写队列。
- 消费者是 RQ `SimpleWorker`（Windows 下用 `WindowsWorker` 子类，关掉 Unix-only death penalty；非 Windows 用 rq 原生 `Worker`）。
- 主 worker 启动顺序：`create_all` → `ensure_runtime_schema` → 恢复 AI 中断任务 → DB 队列补投 RQ → 注册后台 handler → 恢复 stale 后台任务 → 起语义块定时扫描。
- `interview-worker` 启动时跳过通用启动恢复（`WORKER_SECONDARY=1`，日志 `secondary worker: skip startup recovery`），只注册面试队列并执行 `requeue_stale_interview_jobs()`（Redis 锁 `ivplan:recovery:lock` TTL 120s），随后启动 `interview-plan-reconciler` 线程，每 20s 用 `ivplan:reconcile:lock` 串行对账一次（`worker.py`）。
- 注意：`worker.py` 的启动恢复假设面试队列单实例；多实例部署前需要改为按 worker 名区分恢复范围（代码注释亦已标注）。

## 三、任务类型与投递链路

### `chunk_index`（语义块 + 向量化，走 `background` 队列）

- 转写完成后由 `ai_job_tasks._enqueue_chunk_index(video_id)` 投递。
- 定时扫描兜底：`embedding_pipeline.start_auto_scan` 每 300 秒扫一次「有字幕没索引 / 索引过期」的视频，补投 `chunk_index`。
- 处理函数：`background_handlers.handle_chunk_index`（`register_task("chunk_index")`）。

### 缩略图（不走 RQ，走进程内线程池）

- 缩略图由 `thumbnail_worker` 在 backend 进程内的 `ThreadPoolExecutor` 生成，**不进 `background` 队列**：扫描间隔 300 秒（扫满则 10 秒后续投）、每批 200、在飞上限 400、单视频最多尝试 3 次。
- `background_handlers.py` 里旧的 `thumbnail` 注册装饰器是死代码，运行时不可达。不要再按「缩略图走 RQ 后台任务」排查。

### 面试计划 / JD（`interview-plan-job`，走 `interview_plan` 队列）

- 提交：`services/interview_plan_jobs.submit_interview_job(db, user, kind, payload)` 先查该用户同 kind 的 `queued/running` 活跃任务；命中直接返回 `(job, deduped=True)` 且不扣额度。否则计算输入 / 提示词 / 结果结构 / 题库数据 / 模型路由指纹（`services/interview_generation_cache.py`）查结果缓存：命中则**不扣额度、不入队**，直接写入 `status=done/stage=done/cache_hit=true/reused_from_job_id=来源任务` 的任务记录、自动归档、写 `cache_hit` + `done` 日志后返回（缓存任务落库失败回滚并继续正常路径）；未命中才扣 `ai_daily` 配额、建项并写 `input_hash/prompt_version/result_version`，再由 `_push_interview_job` 以 `rq_job_id = ivplan-{job_id}-{rand}` 入队；唯一索引冲突时退回额度并返回已有任务。
- 执行：`run_interview_plan_job(job_id)` 用 `UPDATE ... WHERE status='queued'` 原子抢单（`attempts+1`、`running/starting`），抢单后再次按指纹查缓存：命中则 `_finish_job_from_cache`（归档、置 done/cache 标记，若提交时扣过额度则退回并置 `quota_refunded=true`，写 `cache_hit` + `done` 日志），不再调用模型；未命中才调用 `generate_plan` / `generate_jd`，通过 `progress` 回调把 `web_search → bank/generating` 写入 `stage`；本地流式生成时 `on_delta` 按 1.5s / 240 字符节流把累计输出尾部（最多 24000 字符）写入 `progress_text`，`job_to_dict` 返回 `progressText` 供前端显示实时输出；成功后归档、写 `result` 与 `done`（含版本字段、`cache_hit=false`），并写入出题结果缓存（写入失败不影响完成）；完成/失败/重试时清空 `progress_text`。
- 失败：`attempts < 2` 时回 `queued/retry_wait` 并重投；最终失败调 `_fail_job_and_refund`，用 `quota_refunded` 保证只退一次 `ai_daily` 配额（`quota.refund_ai_daily_quota(user_id)`）。
- 缓存参数：`INTERVIEW_GENERATION_CACHE_ENABLED=true`、`INTERVIEW_GENERATION_CACHE_TTL=604800`（7 天）；缓存写入对象为 `{result, sourceJobId, createdAt, 版本信息}`，按 `user_id` 隔离；提示词 / 结果结构 / 题库内容 / 模型路由变化会自然生成新 key 使旧缓存失效。详见 `docs/architecture/2026-12-16-cache-version-logging.md`。
- 任务事件日志：`interview_plan_job_logs`（迁移 `d4e5f6a7b8c9`）按 `job_id + user_id` 记录 `submitted / enqueued / enqueue_failed / started / stage / first_output / retry / cache_hit / done / failed / recovered`，同时通过 `core/event_log.py` 写标准 JSON 日志（logger `p2.event`，`persist=False`）；日志落库失败只降级为标准日志，不阻断生成。日志只存状态与错误摘要，不存 JD / 简历正文。归档 / 日程 / 缓存清理等跨模块事件另写 `system_event_logs`（迁移 `f6a7b8c9d0e1`）。
- 历史与删除：`GET /api/interview/plan/jobs` 分页返回当前用户的轻量历史项（不含 result 正文），`GET /api/interview/plan/jobs/{id}/logs` 按时间正序返回日志，`DELETE /api/interview/plan/jobs/{id}` 仅允许删除已结束任务并同步清理日志；`queued/running` 任务删除返回 409，跨用户一律 404。任务详情与历史项新增 `cacheHit / reusedFromJobId / promptVersion / resultVersion`；`quota_refunded=true` 时不再注入 quota 快照。
- 资料档案：后台任务成功后、落 `done` 之前调用 `archive_from_job_result` 自动归档（计划 → `bank` 题库、JD → `jd`），按 `(user_id, source_job_id)` 与 `(user_id, kind, content_hash)` 去重；归档失败只记 warning，不影响任务完成。档案独立于任务表，删除生成历史不会删除档案。
- 状态源是 DB 表，Redis 只是管道；任务重入依赖原子更新而非进程内锁，可安全重放。

## 四、后台任务状态机

`background_tasks` 表字段：`kind`、`target_id`、`payload`、`status`、`attempts`、`error`。

- 状态：`queued` → `running` → `done` / `failed`；`attempts` 累计，最多重试 `MAX_ATTEMPTS=3`，超时兜底 `TASK_TIMEOUT_SECONDS=1800`。
- 入队前去重：同一 `(kind, target_id)` 已有 `queued`/`running` 记录则跳过；只有去重命中返回 `None`，投递出错一律抛异常。
- 恢复语义：
  - worker 启动时 `running` → `queued`（进程崩了，没人知道它还活着）；
  - `queued` → 重新 enqueue（Redis 可能丢过）；
  - 处理函数必须幂等 —— 恢复机制会让同一个任务被跑多次。
- 运行期 `reconcile_background_tasks` 挂在主 worker 的 30s 校对线程里，检查 DB 活跃任务在 RQ 里是否还活着，丢了就补投。

`interview_plan_jobs` 的恢复语义：

- `requeue_stale_interview_jobs()` 把 `running` 置回 `queued` 并重投；`queued` 的重投；`attempts >= 2` 的直接置 `failed` 并退额度。
- `reconcile_interview_plan_jobs(limit=50)` 用 `queue.fetch_job(job.rq_job_id)` 判断 RQ job 是否仍为 `QUEUED/STARTED`；孤儿重置队列并补投，重试耗尽则置 failed 退额度。
- 面试任务查询一律带 `user_id`：`latest_job_for_user`、`get_job_for_user`；`routers/interview.py` 对非本人任务返回 404「任务不存在或无权查看」。

## 五、管理接口与任务接口

| 方法 | 路径 | 作用 | 依据 |
|---|---|---|---|
| GET | `/api/ai-jobs` | 转写任务列表；列表加载时顺手对账 DB 与 RQ 状态（管理员） | `routers/ai_jobs.py` |
| GET | `/api/admin/background-tasks/stats` | 后台任务状态统计（queued/running/done/failed） | `routers/admin.py` |
| POST | `/api/admin/background-tasks/requeue` | 手动触发一次 stale 恢复（正常启动时自动跑） | `routers/admin.py` |
| POST | `/api/interview/plan/generate` | 提交模拟面试计划生成任务，返回 `202` + job（额度不足 429） | `routers/interview.py` |
| POST | `/api/interview/plan/jd` | 提交 AI 生成 JD 任务，返回 `202` + job | `routers/interview.py` |
| GET | `/api/interview/plan/jobs/latest?kind=plan\|jd` | 当前用户该类型最新任务（刷新恢复用，按用户隔离） | `routers/interview.py` |
| GET | `/api/interview/plan/jobs?kind=&status=&limit=&offset=` | 当前用户历史生成记录（分页，按创建时间倒序，可按类型/状态筛选） | `routers/interview.py` |
| GET | `/api/interview/plan/jobs/{job_id}/logs` | 当前用户单个任务的事件日志（按时间正序）；非本人 404 | `routers/interview.py` |
| GET | `/api/interview/plan/jobs/{job_id}` | 当前用户单个任务详情（含 `payload`，供历史复用参数）；非本人 404 | `routers/interview.py` |
| DELETE | `/api/interview/plan/jobs/{job_id}` | 删除已结束任务并清理日志；进行中 409，非本人 404 | `routers/interview.py` |
| GET | `/api/admin/cache/stats` | API 响应缓存统计 + `object_cache` 对象缓存统计（L1/L2 命中、miss、set、skip、evict、error） | `routers/admin.py` |
| POST | `/api/admin/cache/clear` | 管理员清空 API 缓存与对象缓存（含出题结果缓存），返回 `{ok, objectKeysDeleted}` 并写 `cache.cleared` 事件 | `routers/admin.py` |
| GET | `/api/admin/versions` | 返回统一版本口径（产品版本 / 缓存 schema / 日志 schema / 提示词与结果结构版本） | `routers/admin.py` |
| GET | `/api/admin/event-logs?category=&event=&limit=` | 查询 `system_event_logs` 统一事件日志（默认 50 条，上限 200 条） | `routers/admin.py` |
| GET | `/api/admin/embeddings/status` | 语义块索引进度：有字幕、已索引、缺口、向量覆盖率 | `routers/admin.py` |
| POST | `/api/admin/embeddings/scan?limit=50` | 手动触发一次缺失扫描 | `routers/admin.py` |
| POST | `/api/admin/embeddings/reindex/{video_id}` | 重建单个视频索引（force 默认 true） | `routers/admin.py` |
| GET | `/api/admin/thumbnails/status` | 缩略图补齐进度（inflight = 排队 + 生成中） | `routers/admin.py` |
| POST | `/api/admin/thumbnails/rescan` | 扫库投递缺失缩略图（线程池，立即返回） | `routers/admin.py` |
| POST | `/api/admin/thumbnails/retry/{video_id}` | 重置失败计数并立刻重试一张 | `routers/admin.py` |
| POST | `/api/admin/thumbnails/retry-failed` | 把已放弃的视频计数清零，让扫描重新捡起 | `routers/admin.py` |

## 六、手动新增一种后台任务

在 `background_handlers.py` 用 `register_task` 登记处理函数；处理函数收 `BackgroundTask` ORM 对象，自己取 `target_id` / `payload`，必须幂等：

```python
from app.services.background_tasks import register_task

@register_task("chunk_index")
def handle_chunk_index(task: BackgroundTask) -> None:
    ...
```

投递：`enqueue_task("chunk_index", target_id=str(video_id))`。

如果是**按用户隔离、耗时长、需要刷新恢复**的任务（如面试计划），不要复用全局去重的 `background_tasks`，按 `interview_plan_jobs` 的模式建专用任务表 + 独立队列 + 用户过滤查询。

## 七、排查

- 转写 / 通用队列：`bash ops/scripts/diagnose.sh` 第 4 段查看注册数与积压；若没有输出，手动查 `docker logs --tail 100 p2-siteyeb-worker-1`。
- 面试计划一直排队或状态不更新：
  1. `docker ps` 确认 `p2-siteyeb-interview-worker-1` 在运行；
  2. `docker logs --tail 100 p2-siteyeb-interview-worker-1` 看是否有 `worker ready` 与 `interview-plan-reconciler` 异常；
  3. 查 DB：`select id,user_id,kind,status,stage,attempts,cache_hit,reused_from_job_id,length(progress_text) as progress_len,rq_job_id,error from interview_plan_jobs order by created_at desc limit 10;`（生成本地计划时可看到 `progress_len` 持续增长；`cache_hit=true` 表示复用了上次结果、未调用模型）
  4. 若怀疑缓存问题：看 `GET /api/admin/cache/stats` 的 `object_cache` 统计，必要时 `POST /api/admin/cache/clear` 清空；注意清缓存会影响所有用户的出题复用与检索 / 画像 / 联网搜索缓存，且不可恢复。
  5. Redis 看队列键 `p2:queue:interview_plan` 是否积压；若 worker 正常但任务卡 queued，下一轮 20s 对账应自动补投。
- 注意：`ops/start.bat` / `ops/start.sh` 的「Restart backend only」分支目前只重建 `backend worker`，**未包含新的 `interview-worker`**；改了面试计划相关后端代码后，需手动补 `docker compose --env-file .env -f infra/docker-compose.yml up -d --build --force-recreate backend worker interview-worker`（或后续把脚本补上，见 `docs/archive/docs-refresh-2026-12-16.md` 待跟进项）。

## 八、数据基线（2026-11-20 口径）

有字幕视频 14,160；语义块 98,271；字幕片段 5,667,374（约 566 万）。实时数字以管理接口为准。

## 待用户确认 / 已知待跟进

- `worker.py` 注释仍写「background 是缩略图/向量化」，实际缩略图已改走进程内线程池，`background` 队列只剩 `chunk_index`；属代码注释，本次未改。
- `ops/start.bat` / `ops/start.sh` 的 backend 重启分支未带上 `interview-worker`；本轮只改文档，脚本待后续修正。