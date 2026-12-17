# 2026-12-16 全量文档校对记录

> 状态：现行（本次校对清单，2026-12-16）

## 一、范围与方法

- 基线：`main` @ `e5cde73`（本轮文档改动在其上，未改业务代码）。
- 触发原因：12-13～12-16 项目前进较多——双 LLM 运行参数与参数版本、面试题库 428 题、AI 面试计划 / JD、本地模型超时放宽、面试计划 RQ 队列化。
- 方法：对照代码常量、compose、Alembic 目录、测试运行结果与 git 提交，逐份更新现行文档；历史过程记录不删正文，只在文头标状态并就地加「后续变化」注记。文档数字带口径与日期。
- 新建：`docs/guides/config-tuning-playbook.md`（配置与阈值调优手册，回答“一个项目反复调什么、P2 当前值是多少、怎么避免联动踩坑”）。

## 二、修改清单

| 文件 | 发现的问题 | 处理 | 依据 |
|---|---|---|---|
| `docs/guides/config-tuning-playbook.md` | 缺少一份集中记录反复调整参数的手册 | 新建：8 类参数（LLM 调用、后台队列、配额限流、缓存数据库、检索 RAG、网关前端、存储转写运维、产品规则）、P2 当前预算表、4 条硬经验、轮询/刷新专项、上线检查清单 | `llm.py`、`interview_plan.py`、`interview_plan_jobs.py`、`schemas.py`、`nginx.conf` 等实读常量 |
| `docs/interview/2026-12-16-interview-plan-ai.md` | 原稿只写到同步生成与本地超时；缺 12-16 下午的超时放宽与队列化 | 文头改“部分现行”，第七节加注记；追加第十节（`dda9ec7` 超时放宽）与第十一节（`e5cde73` RQ 队列化：表结构、配额/重试/恢复、API、前端、worker、验收数字） | `e5cde73`、`dda9ec7`；实测 296s/19 题、66s/3 题 |
| `docs/guides/background-tasks.md` | 只写两套机制与单 worker，与现行三队列、双 worker 不符 | 整篇更新为三套机制（`ai_jobs` / `background` / `interview_plan_jobs`），补双 worker、状态机/阶段、恢复与 20s 对账、管理接口与排查命令；记录 `ops/start` 重启分支未带 `interview-worker` 的缺口 | `services/interview_plan_jobs.py`、`worker.py:193`、compose、`ops/start.*` |
| `docs/architecture/2026-12-13-dual-llm-runtime.md` | 180s/45s 等旧参数仍像现行 | 标“部分现行”，旧值处加注记；追加第十一节：300s 下限、600s 默认、计划 900/930、JD 600/630、动态 `max_tokens`、队列化、实测与测试基线 | `llm.py:59,927`、`schemas.py:263`、`interview_plan.py:108-111,764` |
| `docs/quality/2026-12-16-local-llm-presets-report.md` | 早间快照的 143/431 测试数与“长任务仍超时”结论已过时 | 标“部分现行（早间快照）”；第 9 节更新测试数 180/451、默认 600、120 分钟 296s/19 题不再超时；保留仍成立的风险 | 当日全量测试与队列实测 |
| `docs/interview/2026-12-16-interview-bank-blog-update.md` | 422 题/旧测试数字已过时 | 标“部分现行”，追加后续变化：428 题、56 项目题（新增 X-DISK P12 六问）、18 组、SHA `e4396203b49a`、180/451 | `frontend/src/data/interview` 与 `backend/app/data/interview` 题库 JSON |
| `docs/interview/2026-12-16-interview-question-bank-refresh.md` | 390 题只是中间快照 | 标“部分现行”，第 9 节梳理 390→422→428、当前分布、SHA、测试与接口计数 | 同上 |
| `docs/guides/migrations.md` | 只列 2 个 revision、models 34 | 补全 9 个 revision 链（head `a1b2c3d4e5f7`）、models 35、生产库 `alembic_version` 核对 | `backend/alembic/versions/`、`models.py` |
| `docs/operations/docker.md` | 五服务；缺 `audio-prep` 与 `interview-worker` | 改 7 服务，补两服务说明、重建命令、`ops/start` 重启分支缺口 | `infra/docker-compose.yml`、`ops/start.*` |
| `docs/guides/testing-workflow.md` | 52/406、后端 19 文件/99 项、“无 API 级测试” | 第 0 节改 59 文件/451、30 文件/180 passed 2 skipped、E2E 4 spec；覆盖缺口改“已有部分 API 路由用例”；第 3.1/3.3 同步并给隔离测试库命令 | 2026-12-16 实测 |
| `README.md` / `README_EN.md` | 能力清单缺面试 Agent；架构表缺 `audio-prep`/`interview-worker`；测试基线旧 | 补面试 Agent 与双通道描述、三队列、双 worker、7 服务启动说明、59/451 与 180/2 skipped、新增文档链接 | 同上 |
| `backend/README.md` | 11-20 旧计数（34 models、61 services、19 tests、2 revisions、两队列） | 改 35 models、69 services、19 routers、30 tests/180 passed 2 skipped、9 revisions、三队列双 worker、面试路由、服务分组、环境变量（worker/`BAILIAN_MCP_*`） | `models.py`、`services/`、`routers/`、`alembic/versions/`、compose |
| `CHANGELOG.md` | 停在 11-30，缺 12-13 与 12-16 用户可感知变化 | 追加 12-16 AI 面试计划与后台队列、题库最终口径 428；12-13 双 LLM 参数与本地模型 | 本轮提交与验收 |
| `docs/quality/BUGFIXES.md` | 停在 11-20 | P1 补 12-16 两条：120 分钟本地超时（`dda9ec7`）、刷新丢面试计划（`e5cde73`）；P2 补 JD 薪资仍 10–20K 与简历上传解析（`bd4061c`/`33e1580`） | git 提交与修复说明 |
| `docs/quality/PERFORMANCE.md` | 无 12-16 记录 | 顶部加 12-16：队列解耦前后对比，120 分钟 296s/19 题、20 分钟 66s、JD 34–36s 空载/并发 171.6s | 实测 |
| `docs/guides/mcp.md` | 工具表缺 `web_search` | 补只读 `web_search`（百炼 WebSearch MCP、15s 单次、600s TTL、来源透传） | `mcp/registry.py:105,292` |
| `docs/guides/run.md` / `docs/operations/deploy.md` | 缺 `interview-worker`；deploy 仍写 5 服务 | 补 7 服务说明与面试队列排障；注明 `ops/start` 重启分支不会更新 `interview-worker` | compose、`ops/start.*` |
| `docs/quality/lessons.md` | 缺阈值与异步任务经验 | 追加第六节：超时链对齐、超时×重试预算、持久化状态源、轮询禁 GET 缓存、测试期放宽边界、`max_tokens` 随输出规模 | 本轮踩坑与修复 |
| `docs/interview/01-project-evidence.md` / `04-test-and-evaluation.md` | 12-13 快照（134/55/428、无 API 用例）已落后 | 标“部分现行”，追加 2026-12-16 增补节：新计数、队列、超时参数、实测、仍不能吹的边界；旧快照保留 | 同上 |
| `docs/README.md` | 索引停在 11-30：结构计数、测试数字、docker/migrations/background 描述、缺少新文档条目 | 更新全局口径计数（hooks 14、services 69、models 35、测试 59/451 与 30/180）、各表状态与日期，补 `config-tuning-playbook`、`2026-12-16-interview-plan-ai`、`2026-12-16-interview-bank-blog-update`、本记录 | 实际文件与代码计数 |
| `docs/archive/docs-refresh-2026-12-16.md` | 无本次校对记录 | 新建本文件 | — |

## 三、未改动与已知缺口

- **代码未改**：本轮只动文档，未改业务逻辑、配置或启动脚本。
- **`ops/start.bat` / `ops/start.sh` 重启 backend 分支**：仍只 `up -d --build backend worker`，不会重建 `interview-worker`。已写入 `background-tasks.md`、`docker.md`、`run.md`、`deploy.md` 作为已知缺口，脚本待后续单独修。
- **`docs/2026-12-16-interview-lite-portfolio.md`**：用户未跟踪的既有工作文件，仍写 422 题/旧 commit，本次未触碰、未提交，也不作为现行口径。
- **`docs/quality/2026-12-13-lmstudio-qwen4-3070ti-report.md`**：12-13 时点的 LM Studio 报告，12-16 已切回 Strata 本地端口 47832，索引标为历史参考，正文未改。
- **`docs/architecture/tool-skills-governance.md`**：Agent ToolSpec 仍按 18 个口径；`04d6b5e` 对 `agents/skills.py` 的改动未改变工具数与能力包结构，本次未重写该文档。
- **`docs/eval`、2.x 历史报告、11-16/11-20 发布留档**：按“历史不删”原则保留原数字，不逐份重写。
- **旧冒烟与 E2E**：`demo/evaluation.md` 的 E2E 结果仍是 11-16 历史；本轮未重跑 4 个 spec。

## 四、复核方式

```powershell
# 计数（2026-12-16 实测）
(Get-ChildItem C:\SiteYeb\backend\app\services -Filter *.py | Where-Object Name -ne '__init__.py').Count   # 69
(Select-String C:\SiteYeb\backend\app\models.py -Pattern '__tablename__').Count                              # 35
(Get-ChildItem C:\SiteYeb\backend\alembic\versions -Filter *.py).Count                                     # 9
(Get-ChildItem C:\SiteYeb\backend\tests -Filter test_*.py).Count                                           # 30

# 测试基线（需要隔离测试库与 Redis DB 1）
Set-Location C:\SiteYeb\backend
$env:DATABASE_URL='postgresql+psycopg://p2user:p2user@127.0.0.1:12502/p2learning_test'
$env:REDIS_URL='redis://127.0.0.1:12602/1'
.\.venv311\Scripts\python.exe -m pytest -q

Set-Location C:\SiteYeb\frontend
npx vitest run
```

本次结果：后端 180 passed / 2 skipped；前端 59 文件 / 451 用例通过；文档改动以 `git diff` 为准，提交时只包含本轮 docs 与 README/CHANGELOG 文件。

## 五、2026-12-16 晚补充校对（出题缓存 / 版本 / 日志优化 `d5de91f` 后）

> 以下为同日晚工程优化落地后的增量同步；上文第一～四节保留当日上午校对时的原始记录，数字以本次及 `docs/README.md` 现行口径为准。

- 新建 `docs/architecture/2026-12-16-cache-version-logging.md`：出题结果缓存指纹 / TTL / 命中路径、`cache_store` 接口与容量 / 降级、`system_event_logs` 与冗余索引清理、`versions.py` 口径、事件日志与管理接口、验证部署、后续扩展注意。
- `docs/guides/versioning.md`：补充后端 `core/versions.py` 统一版本口径（产品版本环境变量 / package.json / 回退 `7.6.1` + 缓存 / 日志 / 提示词 / 结果结构版本）、防漂移测试与发布时同步 `FALLBACK_APP_VERSION`。
- `docs/guides/logging.md`：新增第七节统一事件日志（`core/event_log.py`、`system_event_logs`、脱敏截断、任务日志 `p2.event`、归档 / 日程 / 缓存清理事件、`/api/admin/event-logs`）。
- `docs/guides/migrations.md`：revision 13 → 14，head 更新为 `f6a7b8c9d0e1`，补迁移行、生产库索引 114 → 98、运行时 `_ensure_interview_generation_cache` 幂等补列、ORM 模型 40 个与冗余索引清理说明。
- `docs/guides/background-tasks.md`：面试计划 / JD 提交与 worker 两条缓存命中路径、命中不扣 / 退额度、任务新列与 `cache_hit` 日志、管理端缓存 / 版本 / 事件接口、排查 SQL 加 `cache_hit/reused_from_job_id`。
- `docs/guides/config-tuning-playbook.md`：缓存与数据库旋钮、2.3 缓存与版本预算表、队列日志补充出题缓存与统一事件日志、硬经验 9 → 10 条（缓存 key 带版本、命中补退额度、指纹读取不反查库）。
- `docs/quality/PERFORMANCE.md`：顶部追加 `d5de91f` 出题缓存 / 统一对象缓存 / 冗余索引清理的结构性收益记录。
- `docs/interview/2026-12-16-interview-plan-ai.md`：追加第十六节（缓存指纹、两条命中路径、对象缓存迁移、迁移与索引、版本 / 事件日志、定向回归 85 项、部署结果）。
- `docs/architecture/2026-12-16-ai-interview-platform-architecture.md`：更新与现有 P2 的衔接、技术选型缓存 / 可观测行、数据模型沿用 `system_event_logs`、管理接口（缓存 / 版本 / 事件日志）。
- `docs/README.md`、`backend/README.md`、`docs/guides/testing-workflow.md`、`docs/interview/01-project-evidence.md`（新增 E-39 与增补）、`docs/interview/04-test-and-evaluation.md`（8.3）：同步结构计数（40 ORM / 74 services / 14 revision / 34 测试文件）、head、缓存 / 版本 / 日志入口与测试口径。
- 未重跑全量后端套件；本轮定向回归 85 项通过、前端构建与面试相关 22 项通过；生产库已迁移至 `f6a7b8c9d0e1` 并完成 backend / worker / interview-worker 重建。