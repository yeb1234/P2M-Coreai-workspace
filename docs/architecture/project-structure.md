# 项目结构与代码目录规约

> 状态：现行（2026-12-17 全量核对并重写；替代 2026-11-16 的旧根目录提案，旧稿存档于 [archive/2026-11-16-project-structure-proposal.md](../archive/2026-11-16-project-structure-proposal.md)）

这份文档只写**当前真实存在**的目录和边界。目标不是把文件摆整齐，而是让接手的人能在 5 分钟内回答三个问题：业务入口在哪、数据与迁移怎么改、交付物与运行数据怎么隔离。

## 1. 仓库顶层

```text
SiteYeb/
├── frontend/             React 19 + Vite 8 + TypeScript 前端（源码、测试、构建产物）
├── backend/              FastAPI 应用、Agent、检索、迁移、pytest 与运维脚本
├── configs/              7 个纳管配置资产（提示词/检索/向量/LLM/数据库/治理 + manifest）
├── infra/                Compose 各覆盖层、nginx/Caddy、Lite / Lite Demo / 共享 PG、Redis
├── ops/                  启停、备份、诊断、日志查询与按需 QA/数据脚本（不参与镜像构建）
├── artifacts/            demo、面试 mock、监控页、桌面发布包、设计稿等展示与交付物
├── data/                 视频库、模型、日志、缓存等运行数据（默认不入库）
├── docs/                 文档中心，按 guides / architecture / operations / interview / quality / releases / archive 分目录
├── README.md             中文项目主页
├── README_EN.md          英文项目主页
├── README_cn.md          历史长版中文说明（保留兼容旧链接）
├── CHANGELOG.md          面向用户的版本变更（唯一现行变更日志）
├── LICENSE               MIT 许可文本
├── SECURITY.md           安全边界与报告方式
├── CONTRIBUTING.md       开发、验证、提交与文档约定
├── .env.example          环境变量模板（真实 .env 永不入库）
└── docker-compose.recover.yml
```

顶层原则：

- **代码与运行数据分离**：`data/`、`backups/`、`*.log`、`*.db`、`output/`、`thumbnails/`、`sprites/`、`work/` 不入库。
- **只保留一份现行变更日志**：根 `CHANGELOG.md`；`docs/archive/changelog.md` 是 2.x 历史记录。
- **演示/交付物与产品源码分离**：展示页、监控看板、桌面安装包放 `artifacts/`，不混进前后端源码。
- **临时验收产物不入库**：`.ui-audit/`、`.tmp/`、`frontend/test-results/`、`frontend/.tmp-ui-audit*.mjs`、`frontend/dist-lite/`、`frontend/dist-interview-lite/` 等已在 `.gitignore` 中忽略（`frontend/src/interview-lite/` 源码除外，由对应功能分支自行管理）。

## 2. frontend/

```text
frontend/
├── src/
│   ├── components/       35 个业务组件目录（interview、layout、video、settings 等）
│   ├── config/           pageRegistry.tsx（33 个注册页面）、功能开关、版本元信息
│   ├── data/             面试题库/知识库/项目档案等静态数据（与 backend/app/data 同步）
│   ├── hooks/            14 个 use* hook + index.ts
│   ├── lib/              API 客户端、SSE、导入导出、主题、存储与恢复工具
│   ├── plugins/          5 个 dashboard 插件与注册表
│   ├── stores/           15 个 Zustand store
│   ├── types/            TypeScript 类型
│   ├── interview-lite/   面试 Lite 独立入口（当前工作区进行中）
│   └── __tests__/        61 个 Vitest 单测/组件测试
├── tests/contracts/      1 个契约回归
├── tests/e2e/            4 个 Playwright spec 与快照
├── public/               静态资源、面试书 JSON、环境音
├── dist/                 构建产物（不入库，由 nginx 挂载）
└── vite.config.ts / vitest.config.ts / playwright.config.ts / tsconfig*.json
```

结构约定：

- 页面级组件放 `src/components/<domain>/`，跨页面小组件放 `src/components/shared/`。
- 服务端状态与页面本地状态分开：持久化用户数据走 `lib/*Api.ts`；Zustand 只放跨组件 UI/会话状态。
- 大型页面优先按「容器页 + 子面板」拆；`InterviewPage` 已将书库、知识库、题目抽屉拆成 `React.lazy` 按需 chunk，后续大页面沿用该做法。
- 题库、知识库等 JSON 同时被前后端读取；修改时两边同步并跑版本/哈希检查。
- 路径别名与构建行为以 `vite.config.ts` 为准；详见 [frontend/README.md](../../frontend/README.md)。

## 3. backend/

```text
backend/
├── app/
│   ├── main.py           FastAPI 装配、中间件、异常处理、路由注册、静态挂载
│   ├── database.py       引擎、Session、ensure_runtime_schema、健康检查
│   ├── models.py         41 个 ORM 模型（按领域分区注释，单文件暂不拆）
│   ├── schemas.py / asset_schemas.py   Pydantic 请求/响应模型
│   ├── tables.py         向量表 DDL 唯一来源
│   ├── migrations.py     legacy create_all + ALTER 兜底（与 Alembic 并存）
│   ├── auth.py / worker.py / audio_prep.py
│   ├── routers/          19 个业务路由（含 ops / mcp）
│   ├── agents/           chat_agent、plan_agent、tools、tool_registry/runtime、skills、write_guard
│   ├── services/         78 个服务模块（当前扁平；按域分组见 §3.2）
│   ├── core/             csrf、errors、event_log、observability、tracing、versions
│   ├── mcp/              MCP 注册表
│   ├── data/             内置题库/知识库/项目档案 JSON
│   └── utils/            文件、路径、序列化、文本清洗
├── alembic/              15 个 revision，head a7c8d9e0f1a2
├── tests/                39 个 pytest 文件
├── scripts/              数据回填、建块、迁移、验收脚本（入口见 [backend/scripts/README.md](../../backend/scripts/README.md)）
├── static/               占位图片
├── Dockerfile / Dockerfile.batch / Dockerfile.gpu
└── requirements.txt / requirements-cuda.txt
```

### 3.1 请求与依赖方向

```text
routers (HTTP/SSE)
  → agents (工具编排、写确认)
  → services (检索、LLM、记忆、面试、队列、缓存)
  → models / database / Redis / Qdrant-pgvector
core / utils 被各层复用，不反向依赖 routers
```

- 路由层只做鉴权、参数校验、响应编排；业务逻辑进 `services/`。
- 模型调用统一走 `services/llm.py` / `llm_client.py` 与 `agents/tool_runtime.py` 的退避、预算与审计，不在路由里直接打 SDK。
- 所有写动作经 `agents/write_guard.py` 确认与审计；每轮最多 1 个写动作。
- 数据库迁移新增表/列必须同时补 Alembic revision 与 `database.ensure_runtime_schema()` 幂等兜底，详见 [guides/migrations.md](../guides/migrations.md)。

### 3.2 services 当前域分组（逻辑分组，不改变 import 路径）

| 域 | 代表模块 |
|---|---|
| 检索与向量 | `hybrid_search`、`hybrid_retriever`、`lexical`、`retrieval_meta`、`vector_store`、`vector_version`、`embeddings`、`embedding`、`embedding_pipeline`、`chunker`、`query_rewrite`、`query_enhancer`、`rerank_client`、`reranker`、`upstream_rate_limit`、`retrieval_postprocessor` |
| 转录与媒体 | `file_scanner`、`transcribe_whisper`、`ffmpeg_audio`、`subtitle_cleaner`、`subtitle_corrector`、`subtitle_writer`、`write_md`、`thumbnail_worker`、`sprite`、`ollama_summarize`、`media_asset_queue` |
| 任务与队列 | `ai_jobs`、`ai_job_tasks`、`ai_job_rules`、`admin_ai_queue`、`background_tasks`、`background_handlers`、`rq_client`、`daily_digest`、`lite_activity` |
| LLM 与 Agent | `llm`、`llm_client`、`langchain_chat`、`rag_chain`、`intent_recognition`、`assistant_presets`、`runtime_config`、`prompts`、`note_ai`、`web_search_mcp`、`agent_actions` |
| 记忆与档案 | `memory`、`memory_extract`、`memory_conflicts`、`profile`、`journey`、`learning_context`、`user_data_cleanup` |
| 面试与题库 | `interview_ai`、`interview_plan`、`interview_plan_jobs`、`interview_generation_cache`、`interview_library`、`interview_custom_questions`、`interview_archives`、`interview_schedules`、`interview_input_analysis`、`interview_kb_compare`、`interview_projects`、`resume_parser` |
| 缓存与基础 | `api_cache`、`cache_store`、`redis_keys`、`rate_limit`、`quota`、`admin_health`、`admin_library`、`admin_settings`、`asset_registry`、`video_serialization`、`video_mentions`、`note_library` |

**为什么暂不把 78 个 service 物理拆成子包**：所有 import 均为平铺 `app.services.xxx`，外部脚本与测试也按该路径导入；在单开发者阶段，一次动数十处 import 的风险大于目录观感收益。触发物理拆分的前置条件是：出现第二位长期维护者，或同一域需要独立部署/独立测试边界。届时按上表分批迁移并保留旧路径 re-export 一个版本。

如需更细的后端模块说明看 [backend/README.md](../../backend/README.md)。

## 4. configs/、infra/、ops/、artifacts/

| 目录 | 结构与边界 |
|---|---|
| `configs/` | `manifest.yaml` 列出 7 个可版本化资产：`prompts/runtime_prompts.py`、`prompts/clientPrompts.ts`、`retrieval.yaml`、`vector.yaml`、`llm.yaml`、`database.yaml`、`governance.yaml`。只放非密钥配置；API Key/Base URL 留在 `.env` 与 `AppSetting`。 |
| `infra/` | 主 `docker-compose.yml` 与 `gpu/batch/https/pg/shared/lite` 覆盖层；`nginx.conf`、`nginx-security-headers.conf`、`Caddyfile`；`infra/lite/`、`infra/lite-demo/`、`infra/shared/` 各自的 `.env.example` 与探针脚本。 |
| `ops/` | 顶层 `start.bat`、`start.sh`、`stop.py`、`cpu-wav-console.*`、`p2-transcribe.bat`；`ops/scripts/` 85 个脚本按用途在 [ops/README.md](../../ops/README.md) 与 [ops/scripts/README.md](../../ops/scripts/README.md) 中建目录，不移动文件以免破坏脚本里的相对路径。 |
| `artifacts/` | `ai-interview-mock/`、`desktop-release/`、`interview-prep/`、`pipeline-monitor/`、`ui-design-runs/` 等展示/交付产物；`ui-design-runs/` 本地产物不入库。 |

## 5. docs/ 文档结构

```text
docs/
├── README.md             文档中心与总口径
├── project-story.html    项目故事页
├── guides/               上手、测试、迁移、日志、配置、版本
├── architecture/         当前架构与设计
├── operations/           部署、Docker、云、追踪、安全
├── interview/            面试计划、题库、安排复盘、面试材料
├── quality/              性能、缺陷、实测、经验、交付审计
├── releases/             版本发布记录与阶段复盘
├── archive/              历史报告与旧提案（不照做）
├── adr/ pr/ reports/ eval/ demo/ assets/
```

2026-12-17 治理时把 76 篇原本平铺在 `docs/` 根目录的文档迁入上述子目录，并自动重算了跨文档相对链接与全仓库路径引用：

| 原位置 | 新位置 |
|---|---|
| `docs/run.md`、`testing-workflow.md`、`versioning.md`、`config-tuning-playbook.md`、`migrations.md`、`logging.md`、`background-tasks.md`、`mcp.md`、`runtime-paths.md`、`theme-import-export.md`、`todo-reminder-input-rules.md`、端口号段规划页 | `docs/guides/` |
| 模型退避、缓存版本日志、双 LLM、SiliconFlow 限流、检索主设计、记忆设计、工具治理、数据清洗、存储审计、可维护性、可研架构、`project-structure.md` | `docs/architecture/` |
| `deploy.md`、`deploy-tencent.md`、`docker.md`、`langfuse-tracing.md`、`security-audit.md`、`tencent-cloud-ready-demo.md` | `docs/operations/` |
| 面试计划、题库、安排复盘、题库新题区讨论 | `docs/interview/` |
| `PERFORMANCE.md`、`BUGFIXES.md`、`lessons.md`、本地模型实测与评估记录 | `docs/quality/` |
| 6.0/7.0/7.1/7.2 发布记录、3.0 beta、设计系统 PR、阶段报告 | `docs/releases/` |
| 2.x 报告、旧路线图、旧校对记录、旧版说明 | `docs/archive/` |

根目录仅保留：`README.md`、`project-story.html`，以及因工作区有未提交改动暂留的 `retrieval-tuning.md`、`docs-refresh-2026-12-17.md`。

## 6. 新文件该放哪：判定表

| 要新增的东西 | 位置 |
|---|---|
| 新的业务 API 路由 | `backend/app/routers/<domain>.py`，在 `main.py` 注册；业务逻辑写 `services/` |
| 新的模型调用/重试/路由 | `backend/app/services/llm*.py` 或复用 `tool_runtime`，同步更新退避总章 |
| 新的后台任务 | `services/ai_job_tasks.py` / `background_handlers.py` / `interview_plan_jobs.py`，不要直接塞路由 |
| 新的 ORM 表 | `models.py` + Alembic revision + `ensure_runtime_schema()`，同步 `docs/guides/migrations.md` |
| 新配置阈值 | 先看 `configs/*.yaml` 是否纳管；密钥只进 `.env.example` 注释与 `.env` |
| 新页面 | `frontend/src/components/<domain>/`，在 `config/pageRegistry.tsx` 注册 |
| 新测试 | 单测进 `frontend/src/__tests__/`；契约进 `frontend/tests/contracts/`；后端进 `backend/tests/test_<domain>.py` |
| 新运维脚本 | 一次性放 `ops/scripts/` 并在 README 登记；被产品流程依赖的放 `ops/` 或 `backend/scripts/` |
| 新文档 | 按 §5 目录放；在 `docs/README.md` 登记；文头写状态与校对日期 |
| 运行数据/截图/临时日志 | 放 `data/`、`.ui-audit/`、`.tmp/` 或 `backups/`，不要进源码树 |

## 7. 仍待治理项（不在本次强行动手）

1. `backend/app/models.py` 41 个模型单文件约 52KB；拆分需要同时改 Alembic env/base metadata 与所有 import，排入后续版本。
2. `ops/scripts/` 85 个脚本平铺，已通过 README 分类；老截图脚本与一次性 smoke 脚本可在确认无人引用后移入 `ops/scripts/archive/`。
3. 前端 `InterviewPlanTab.tsx`（约 129KB）等超大组件应继续按子面板/纯函数拆分，前提是有测试覆盖后再动。
4. 文档内仍有少量日期早于当前版本的快照数字，均已在文头标注历史/部分现行；逐篇改正文的工作随功能迭代进行，不做一次性大改。