# P2 文档中心

> 状态：现行（最后校对 2026-12-17）

这里管全项目文档：按「读者现在要做什么」分目录，而不是按文件产生时间堆在 `docs/` 根下。写新文档或改老文档前，先在这里定位；历史过程稿放入 `archive/`，现行文档保持与代码和配置一致。

## 先看哪几篇

| 想做什么 | 先看 |
|---|---|
| 了解产品、跑起来 | [README.md](../README.md) → [guides/run.md](guides/run.md) |
| 看代码目录与模块边界 | [architecture/project-structure.md](architecture/project-structure.md) → [backend/README.md](../backend/README.md) → [frontend/README.md](../frontend/README.md) |
| 本地开发、测试、发版 | [guides/testing-workflow.md](guides/testing-workflow.md) → [guides/versioning.md](guides/versioning.md) → [CONTRIBUTING.md](../CONTRIBUTING.md) |
| 部署与运维 | [operations/docker.md](operations/docker.md) → [operations/deploy.md](operations/deploy.md) → [guides/background-tasks.md](guides/background-tasks.md) |
| 排查模型/检索异常 | [architecture/2026-12-17-model-backoff-strategy.md](architecture/2026-12-17-model-backoff-strategy.md) → [architecture/2026-12-16-siliconflow-rate-limit.md](architecture/2026-12-16-siliconflow-rate-limit.md) → [guides/logging.md](guides/logging.md) |
| 面试与题库功能 | [interview/2026-12-16-interview-plan-ai.md](interview/2026-12-16-interview-plan-ai.md) → [interview/2026-12-17-question-bank-new-area-discussion.md](interview/2026-12-17-question-bank-new-area-discussion.md) |
| 看交付前检查与欠账 | [quality/2026-12-17-delivery-structure-audit.md](quality/2026-12-17-delivery-structure-audit.md) → [quality/PERFORMANCE.md](quality/PERFORMANCE.md) → [quality/BUGFIXES.md](quality/BUGFIXES.md) |

## 目录约定

| 目录 | 放什么 | 不放什么 |
|---|---|---|
| `guides/` | 上手、测试、迁移、日志、配置调优、版本规则、运行路径 | 一次性事故记录 |
| `architecture/` | 当前架构、数据流、模型退避、检索、记忆、工具治理、目录规约 | 过期方案快照 |
| `operations/` | 部署、Docker、云主机覆盖层、追踪、安全审计、演示环境 | 本地临时脚本说明 |
| `interview/` | 面试计划、题库、安排复盘、面试材料与展示页 | 未定稿的普通业务设计 |
| `quality/` | 性能、缺陷台账、实测记录、经验教训、交付审计 | 版本发布说明 |
| `releases/` | 按版本归档的发布记录与阶段性重构报告 | 日常 PR 过程 |
| `archive/` | 历史报告、旧路线图、旧校对记录、旧版说明 | 会被代码/脚本引用的现行规范 |
| `adr/`、`pr/`、`reports/`、`eval/`、`demo/`、`assets/` | 决策记录、PR 留档、专项报告、评估资产、演示页、图片资产 | 运行日志与构建产物 |

文档文头必须带状态：`现行`、`事实已核实`、`部分现行`、`历史参考`、`历史快照`、`历史留档`、`讨论稿`、`方案评审稿`。过期不改写史实，只在文头标注状态并追加「后续变化」。数字带截止日期和统计口径。

## 全局口径（2026-12-17 核对）

### 版本与入口

- 当前产品版本：**P2 7.7.3**（`frontend/package.json` 为单一事实源，后端从 `app/core/versions.py` 读取）。
- 技术栈：React 19 + Vite 8 + TypeScript 6；FastAPI + SQLAlchemy 2 + Alembic；PostgreSQL 17 + pgvector；Redis 7 + RQ；本地 Strata Qwen4 / 外部 DeepSeek V4.1 Flash / SiliconFlow embedding 与 rerank。
- 仓库形态：单仓库 monorepo，`frontend/`、`backend/`、`configs/`、`infra/`、`ops/`、`artifacts/`、`docs/`、`data/`。

### 端口与入口

端口规则：`<服务前缀><两位项目号>`，P2 尾号 `02`。`123` 前端 Web，`124` 后端 API，`125` 数据库，`126` 缓存/中间件。

| 用途 | 端口 | 说明 |
|---|---|---|
| P2 Media 前端 Web | `80`、`12302` | nginx 静态托管 + `/api` 同源反代 |
| P2 Media 后端 API | `127.0.0.1:12402` | 只绑回环；对外统一走 `http://localhost/api` |
| P2 Media 前端 dev | `12322` | Vite，`/api` 代理到 `127.0.0.1:12302` |
| P2 Media PostgreSQL | `127.0.0.1:12502` | 只绑回环，Media 专用库 |
| P2 Media Redis | `127.0.0.1:12602` | 只绑回环 |
| P2 Lite 前端 Web | `12305` | profile=lite；本机与 P5 并存时用 `12315` |
| P2 Lite 后端 API | `127.0.0.1:12705` | 只绑回环；本机并存时用 `12715` |
| P2 Lite Demo 前端 Web | `12306` | 独立演示入口；本机与 P6 并存时用 `12316` |
| P2 Lite Demo 后端 API | `127.0.0.1:12706` | 独立 `db_p2_demo`；本机并存时用 `12716` |
| Lite / Demo 共享 PostgreSQL | `127.0.0.1:12500` | `shared-postgres`，库 `db_p2` / `db_p2_demo` |
| Lite / Demo 共享 Redis | `127.0.0.1:12600` | `shared-redis`，Lite DB 1 / Demo DB 5 |
| 只读流水线监控 | `127.0.0.1:12702` | 独立进程，不在 compose 内 |

已作废、不要再出现的写法：`11000+(n−1)×100` 号段、`11102` / `11112` / `11122` / `11132` / `11142` / `11162`、「backend 不映射宿主端口」。Lite / Demo 的 `12305` / `12306` 是 compose 默认值；本机多项目并存只通过 gitignored 的本地 `.env` 改为 `12315` / `12316`。

### 数据基线（2026-12-17 实测）

| 项 | 数量 |
|---|---|
| `videos` | 14,369 |
| `content_chunks` | 98,473（缺向量 0，平均约 566 字/块） |
| `subtitle_segments` | 5,664,806 |
| 面试题库静态题 | 723 题（原有 428 + 四类完整版学习题库 295） |
| 用户新题区 | PostgreSQL `interview_questions`，按账号隔离，运行时合并展示 |

旧文档中的 `60,259` / `3,593,723` / `8,785` 是 2026-11-16 历史快照，不再作为当前基线。

### 结构计数（2026-12-17 实测）

- 前端注册页面 33 个（`frontend/src/config/pageRegistry.tsx` 的页面条目）；zustand store 15 个（`src/stores/`，不含 `index.ts`）；14 个 `use*` hook + `index.ts`；dashboard 插件 5 个；组件目录 35 个。
- 后端 router 19 个（`backend/app/routers/*.py`，不含 `__init__.py`）；service 78 个（`backend/app/services/*.py`，不含 `__init__.py`）；ORM 模型 41 个（`models.py` 的 `__tablename__` 计数）；Alembic 15 个 revision（head `a7c8d9e0f1a2`，面试新题区表），同时保留 legacy `migrations.py` / `ensure_runtime_schema()` 兜底。
- Compose 服务 7 个：`postgres`、`redis`、`backend`、`audio-prep`、`frontend`、`worker`、`interview-worker`；队列三条：`ai_jobs`、`background`、`interview_plan`。
- 前端测试：`src/__tests__` 61 个 + `tests/contracts` 1 个 = 62 个文件；2026-12-17 晚全量 479 个用例通过、`npm run build` 通过；`tests/e2e` 4 个 spec（本轮未重跑）。
- 后端测试：`backend/tests` 39 个 `test_*.py`；最新完整基线为 2026-12-17 晚 RX 7800 XT 实测 228 passed / 2 skipped（早于之后新增的回归用例）；v7.7.3 定向回归 48 passed；全量套件包含实时探活/外部依赖用例，2026-12-17 本轮跑到约 27% 未等到结束，不宣称全量通过。
- 面试题库：原有 428 题（常规 294 / 我的项目追问 56 / 手撕代码 78）+ 完整版学习题库 295 题（常规 Agent 开发 93 / 常规 Agent FDE 80 / 制造业 FDE 86 / 本地大模型与端侧部署 36）；提示词版本 `ip-plan-2026.12.17.5`。

## 根目录门面

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [README.md](../README.md) | 中文主页：能力、形态、端口、快速开始、测试、文档入口 | 现行 | 2026-12-17 |
| [README_EN.md](../README_EN.md) | 英文主页，与中文主页同结构 | 现行 | 2026-12-17 |
| [README_cn.md](../README_cn.md) | 2026-11-20 旧版长说明，保留兼容旧链接 | 历史留档 | 2026-11-30 |
| [CHANGELOG.md](../CHANGELOG.md) | 面向用户的版本变更，当前以这份为准 | 现行 | 2026-12-17 |
| [LICENSE](../LICENSE) | MIT 许可文本 | 现行 | 2026-12-17 |
| [SECURITY.md](../SECURITY.md) | 安全边界、密钥管理、漏洞与敏感问题报告方式 | 现行 | 2026-12-17 |
| [CONTRIBUTING.md](../CONTRIBUTING.md) | 开发约定、提交与发版检查单、文档维护规则 | 现行 | 2026-12-17 |
| [backend/README.md](../backend/README.md) | 后端入口：模块、路由、队列、迁移、环境变量、测试 | 现行 | 2026-12-17 |
| [frontend/README.md](../frontend/README.md) | 前端入口：目录、构建、测试、懒加载与状态约定 | 现行 | 2026-12-17 |
| [ops/README.md](../ops/README.md) | 启停、诊断、备份、验收脚本分类入口 | 现行 | 2026-12-17 |
| [infra/README.md](../infra/README.md) | Compose 各覆盖层与 Lite/Demo 入口 | 现行 | 2026-12-17 |
| [configs/README.md](../configs/README.md) | 7 个配置资产说明与密钥边界 | 现行 | 2026-12-17 |

## docs/ 文档地图

### guides/ · 上手、开发与规则

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [guides/run.md](guides/run.md) | 本机怎么起：启动菜单、端口、dev 代理、常见起不来与排障 | 事实已核实 | 2026-12-17 |
| [guides/testing-workflow.md](guides/testing-workflow.md) | 测试怎么跑、测试盘点、覆盖缺口、隔离测试库 | 部分现行 | 2026-12-17 |
| [guides/versioning.md](guides/versioning.md) | 产品版本唯一事实源、非产品版本常量、发布流程 | 现行 | 2026-12-17 |
| [guides/config-tuning-playbook.md](guides/config-tuning-playbook.md) | 配置与阈值调优手册：超时/重试/队列/缓存/检索/模型退避预算与上线清单 | 现行 | 2026-12-17 |
| [guides/background-tasks.md](guides/background-tasks.md) | 三套后台机制、双 worker、状态机、恢复与排查 | 事实已核实 | 2026-12-17 |
| [guides/migrations.md](guides/migrations.md) | Alembic 15 revision 现状与 legacy 迁移并存流程 | 事实已核实 | 2026-12-17 |
| [guides/logging.md](guides/logging.md) | 日志通道、JSONL 字段、脱敏、logq、统一事件日志 | 现行 | 2026-12-17 |
| [guides/mcp.md](guides/mcp.md) | MCP HTTP/stdio 接入、工具清单、写确认约定 | 现行 | 2026-12-17 |
| [guides/runtime-paths.md](guides/runtime-paths.md) | 运行路径与视频库挂载 | 现行 | 2026-11-16 |
| [guides/theme-import-export.md](guides/theme-import-export.md) | 主题导入导出 JSON 格式与校验 | 现行 | 2026-11-16 |
| [guides/todo-reminder-input-rules.md](guides/todo-reminder-input-rules.md) | 待办快捷输入与提醒规则 | 部分现行 | 2026-11-16 |
| [guides/2026-11-16-端口号段规划.html](guides/2026-11-16-端口号段规划.html) | 五位端口号段规划页与已作废写法 | 现行 | 2026-11-16 |

### architecture/ · 架构与核心设计

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [architecture/project-structure.md](architecture/project-structure.md) | **现行目录规约**：仓库分层、模块边界、文档位移表、结构整理原则 | 现行 | 2026-12-17 |
| [architecture/2026-12-17-model-backoff-strategy.md](architecture/2026-12-17-model-backoff-strategy.md) | **模型退避策略总章**：LLM 错误分类、节流/冷却、指数退避与总预算、跨通道规则、embedding/rerank 限流 | 现行 | 2026-12-17 |
| [architecture/2026-12-16-siliconflow-rate-limit.md](architecture/2026-12-16-siliconflow-rate-limit.md) | 硅基流动 embedding/rerank 限流口径、客户端 RPM/TPM 窗口、429/5xx 退避与每日用量估算 | 现行 | 2026-12-17 |
| [architecture/2026-12-16-cache-version-logging.md](architecture/2026-12-16-cache-version-logging.md) | 出题缓存、对象缓存 `cache_store`、版本口径、统一事件日志与索引清理 | 现行 | 2026-12-17 |
| [architecture/2026-12-13-dual-llm-runtime.md](architecture/2026-12-13-dual-llm-runtime.md) | 双 LLM 运行时：本地 Qwen4 + 外部 DeepSeek V4.1、参数版本、快捷选型与降级验收 | 部分现行 | 2026-12-17 |
| [architecture/2026-12-16-assistant-compound-write-chain.md](architecture/2026-12-16-assistant-compound-write-chain.md) | 助手复合写链路：摘要保存、确认、回执与撤回 | 现行 | 2026-12-17 |
| [architecture/2026-12-16-ai-interview-platform-architecture.md](architecture/2026-12-16-ai-interview-platform-architecture.md) | AI 全自动面试平台产品计划与技术架构（含双机位、动态题库、评分与风险） | 方案评审稿 | 2026-12-17 |
| [architecture/retrieval-metadata-design.md](architecture/retrieval-metadata-design.md) | 检索主设计：三路召回 + 加权 RRF、df 闸门、重排降级、引用链路 | 现行 | 2026-11-16 |
| [retrieval-tuning.md](retrieval-tuning.md) | 检索调参与 A/B 评估方法、现行阈值补注（工作区有未提交改动，暂留根目录） | 部分现行 | 2026-12-17 |
| [architecture/memory-system-design.md](architecture/memory-system-design.md) | 记忆四层结构、压缩与抽取参数、已知缺陷四条 | 部分现行 | 2026-11-16 |
| [architecture/tool-skills-governance.md](architecture/tool-skills-governance.md) | 工具与 Skill 治理：ToolSpec、能力包、意图路由、预算/超时/熔断、MCP 联网搜索接入 | 现行 | 2026-12-17 |
| [architecture/storage-sync-audit.md](architecture/storage-sync-audit.md) | 前端存储矩阵：IndexedDB 双写 / 纯本地 / 后端同步 | 部分现行 | 2026-11-16 |
| [architecture/data-quality-cleanup.md](architecture/data-quality-cleanup.md) | 入库到检索的四段清洗管线、去重与广告清理 | 部分现行 | 2026-11-16 |
| [architecture/maintainability.md](architecture/maintainability.md) | 分层与依赖方向、坏味道清单、已修与未修技术债 | 部分现行 | 2026-11-16 |

### operations/ · 部署与运维

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [operations/docker.md](operations/docker.md) | 七服务 compose：镜像、卷、端口、健康检查、常用命令 | 事实已核实 | 2026-12-17 |
| [operations/deploy.md](operations/deploy.md) | 部署与回滚主流程：构建、探针、HTTPS、备份恢复、排障 | 事实已核实 | 2026-12-17 |
| [operations/deploy-tencent.md](operations/deploy-tencent.md) | 腾讯云覆盖层：资源上限、日志轮转、配额与限流、内网 embedding | 事实已核实（容量为历史估算） | 2026-11-30 |
| [operations/langfuse-tracing.md](operations/langfuse-tracing.md) | Langfuse v4 追踪：自托管实例、注入点、脱敏、fail-open 与验收 | 现行 | 2026-11-30 |
| [operations/security-audit.md](operations/security-audit.md) | 两轮安全审计：Cookie/CSRF、限流、安全头、SSRF、遗留项复核 | 历史审计记录（已复核） | 2026-11-16 |
| [operations/tencent-cloud-ready-demo.md](operations/tencent-cloud-ready-demo.md) | 腾讯云轻量演示环境规格、启动、预置数据与边界 | 演示方案 | 2026-11-16 |

### interview/ · 面试、题库与面试材料

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [interview/2026-12-16-interview-plan-ai.md](interview/2026-12-16-interview-plan-ai.md) | AI 模拟面试计划与 JD 全记录：生成链路、简历解析、RQ 队列、资料档案、历史日志、模型快捷选型、外部模型分段出题、超全学习版与三类内置题库（572 题） | 现行 | 2026-12-17 |
| [interview/2026-12-17-question-bank-new-area-discussion.md](interview/2026-12-17-question-bank-new-area-discussion.md) | 题库「新题区」与管理方案：PostgreSQL 混合表设计、分类、引用子表、JSON 对比、导入与缓存衔接 | 讨论稿 + 落地记录 | 2026-12-17 |
| [interview/2026-12-16-interview-schedule.md](interview/2026-12-16-interview-schedule.md) | 面试安排与复盘助手：表结构、接口、周历联动、复盘与验证 | 现行 | 2026-12-16 |
| [interview/2026-12-16-interview-question-bank-refresh.md](interview/2026-12-16-interview-question-bank-refresh.md) | 题库三线拆分过程记录（390→422→428） | 部分现行 | 2026-12-16 |
| [interview/2026-12-16-interview-bank-blog-update.md](interview/2026-12-16-interview-bank-blog-update.md) | 题库并入博客 32 题与新项目追问记录 | 部分现行 | 2026-12-16 |
| [interview/index.html](interview/index.html) | 单文件面试主页：架构、出题 Agent 功能架构、真实面试双机位规划；明暗主题、打印、手机端适配 | 现行 | 2026-12-17 |
| [interview/01-project-evidence.md](interview/01-project-evidence.md) | 证据地图 E-01～E-39：结论、证据文件、可讲边界 | 部分现行 | 2026-12-17 |
| [interview/02-project-walkthrough.md](interview/02-project-walkthrough.md) | 8 步项目领读 + Mermaid，出题 Agent 与题库建表方案 | 现行 | 2026-12-17 |
| [interview/03-interview-script.md](interview/03-interview-script.md) | 开场、STAR、六主题展开、Q11–Q13 与追问准备 | 现行 | 2026-12-17 |
| [interview/04-test-and-evaluation.md](interview/04-test-and-evaluation.md) | 测试与评估记录、限流/选型与题库口径 | 部分现行 | 2026-12-17 |
| [interview/05-hardening-plan.md](interview/05-hardening-plan.md) | 安全现状、已知缺口与加固计划 | 现行 | 2026-11-30 |
| [interview/demo-prep.html](interview/demo-prep.html) / [demo-prep-qwen3-8b.html](interview/demo-prep-qwen3-8b.html) / [demo-prep-qwen4-max.html](interview/demo-prep-qwen4-max.html) | 演示面试准备页（原版 / Qwen 重制版 / qwen4-max 标注版），内部使用不投屏 | 现行 | 2026-11-30 |

### quality/ · 质量、实测与经验

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [quality/2026-12-17-delivery-structure-audit.md](quality/2026-12-17-delivery-structure-audit.md) | **商业交付级文档与仓库结构审计**：发现项、已修项、缓存/构建/多服务边界与后续路线 | 现行 | 2026-12-17 |
| [quality/PERFORMANCE.md](quality/PERFORMANCE.md) | 性能与规模实测记录、检索延迟、库量与 v7.7.2 / v7.7.3 优化记录 | 现行 | 2026-12-17 |
| [quality/BUGFIXES.md](quality/BUGFIXES.md) | 缺陷修复台账，带 commit 溯源 | 现行 | 2026-12-17 |
| [quality/lessons.md](quality/lessons.md) | 开关、鉴权、并发、阈值与后台任务经验 | 现行 | 2026-12-16 |
| [quality/2026-12-17-local-llm-full-test-7800xt.md](quality/2026-12-17-local-llm-full-test-7800xt.md) | RX 7800 XT 本地模型全量实测与双向兜底验证 | 现行 | 2026-12-17 |
| [quality/2026-12-17-strata-llm-stress-test.md](quality/2026-12-17-strata-llm-stress-test.md) | Strata `qwen4-35b-a3b-gsq-rco-q3_k_xxs` 10 场景压测、29.6k 上下文、并发与模型名修复记录 | 现行 | 2026-12-17 |
| [quality/2026-12-16-local-llm-presets-report.md](quality/2026-12-16-local-llm-presets-report.md) | 本地 Strata 全量测试与双通道参数版本 | 部分现行 | 2026-12-17 |
| [quality/2026-12-13-qwen4-local-offline-eval.md](quality/2026-12-13-qwen4-local-offline-eval.md) | 本机 Strata Qwen4 离线评估：稳定性、延迟、工具路由与 RAG | 现行 | 2026-12-13 |
| [quality/2026-12-13-lmstudio-qwen4-3070ti-report.md](quality/2026-12-13-lmstudio-qwen4-3070ti-report.md) | LM Studio Qwen4 + bge-m3 在 3070 Ti 的实测历史记录 | 历史参考 | 2026-12-16 |
| [quality/retrieval-iteration-report.md](quality/retrieval-iteration-report.md) | 2026-11-16 demo 调参过程记录 | 历史过程记录 | 2026-11-16 |
| [quality/2026-12-01-assistant-page-context-audit.md](quality/2026-12-01-assistant-page-context-audit.md) | 助手页面上下文审计 | 历史参考 | 2026-12-01 |
| [reports/](reports/) | 专项报告：2026-11-17 DB 索引清理、多用户复核、性能审计、字幕清洗/重转写、向量版本，以及 2026-12-17 多模型检索评估 | 历史参考 / 现行评估 | 2026-12-17 |

### releases/ · 发布与阶段记录

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [releases/2026-11-21-7.0-framework-overhaul.md](releases/2026-11-21-7.0-framework-overhaul.md) | 7.0 框架级重构：monorepo、配置资产版本库、发布与回退 | 现行发布记录 | 2026-11-21 |
| [releases/2026-11-20-7.1-workbench.md](releases/2026-11-20-7.1-workbench.md) | 7.1 灵境工作台：健康检查、侧栏排序、笔记三栏、插件版本台账 | 现行发布记录 | 2026-11-20 |
| [releases/2026-11-20-p2-7.2-media-split.md](releases/2026-11-20-p2-7.2-media-split.md) | P2 7.2 产品线拆分：Media / Transcribe / Lite | 现行发布记录 | 2026-11-20 |
| [releases/2026-11-20-p2-7.2-lite.md](releases/2026-11-20-p2-7.2-lite.md) | P2 Lite 边界、共享 2GB PG / Redis、内存验收与 Demo 入口 | 现行 | 2026-11-20 |
| [releases/2026-11-20-6.0-smartagents-release.md](releases/2026-11-20-6.0-smartagents-release.md) | 6.0 SmartAgents 发布说明：工具与模型解耦、HITL 写动作与审计 | 历史发布记录 | 2026-11-20 |
| [releases/release-3.0.0-beta.md](releases/release-3.0.0-beta.md) | 3.0.0-beta 发布记录、破坏性变更与升级步骤 | 历史发布记录 | 2026-11-16 |
| [releases/ai-job-center-refactor-report.md](releases/ai-job-center-refactor-report.md) | AI 任务中心重构方案与过程 | 历史参考 | 2026-11-16 |
| [releases/PR-design-system.md](releases/PR-design-system.md) | 设计系统重构 PR 记录 | 历史 PR 记录 | 2026-11-16 |
| [releases/frontend-build-issue.md](releases/frontend-build-issue.md) | 一次前端构建失败排查留档（坑已不存在） | 历史留档 | 2026-11-16 |
| [releases/folder-checkbox-filter-fix.md](releases/folder-checkbox-filter-fix.md) | 文件夹勾选筛选修复记录 | 历史参考 | 2026-11-16 |
| [releases/tomorrow-worker-batch.md](releases/tomorrow-worker-batch.md) | 2026-11-17 worker 全天批处理一次性计划（已执行） | 历史留档 | 2026-11-30 |

### archive/ · 历史留档（不照做）

- 2.x 技术报告：[2.5](archive/2026-05-11-2.5-technical-report.md) · [2.6](archive/2026-05-11-2.6-technical-report.md) · [2.7](archive/2026-05-12-2.7-technical-report.md) · [2.91](archive/2026-05-13-2.91-technical-report.md) · [2.92](archive/2026-05-16-2.92-technical-report.md) · [2.93](archive/2026-05-16-2.93-technical-report.md) · [2.6 路线图](archive/2.6-roadmap.md) · [2.5–2.92 变更记录](archive/changelog.md)
- 旧架构与旧方案：[2026-11-15 3.0 架构快照](archive/2026-11-15-3.0-architecture.md) · [2026-11-19 bugfix 日志](archive/2026-11-19-bugfix-log.md) · [2026-11-19 补充录播目录记录](archive/2026-11-19-补充录播目录记录.md) · [2026-12-01 P2 收尾报告](archive/2026-12-01-p2-收尾报告.md)
- 改进清单与踩坑：[codex-improvements](archive/codex-improvements.md) · [next-improvement-todo](archive/next-improvement-todo.md) · [today-fixes-and-pitfalls](archive/today-fixes-and-pitfalls.md) · [多用户诊断报告](archive/multi-user-report.md) · [旧演示视频脚本](archive/demo-video-script.md)
- 文档校对记录：[2026-11-16](archive/docs-refresh-2026-11-16.md) · [2026-11-30](archive/docs-refresh-2026-11-30.md) · [2026-12-16](archive/docs-refresh-2026-12-16.md) · [2026-12-17（现行，工作区有未提交改动，暂留根目录）](docs-refresh-2026-12-17.md)

### 其他目录

- **演示**：[demo/README.md](demo/README.md)、`product-demo*.html`、`architecture-demo.html`、`highlights.md`、`demo-script.md`、`diagrams.md`，截图资产在 `demo/assets/`。
- **评估**：[eval/](eval/) 检索评估用例、脚本、结果与 2.94 报告；`eval/matrix_2026-12-17/` 为多模型检索对比工作区（当前未入库）。
- **PR**：[pr/README.md](pr/README.md)（PR-001 安全加固 / PR-002 会话 Cookie / PR-003 存储治理 / PR-004 学习路径）。
- **ADR**：[adr/0002-note-ai-and-mcp.md](adr/0002-note-ai-and-mcp.md)。
- **品牌与截图**：[assets/](assets/)；[project-story.html](project-story.html) 为可独立打开的项目故事页。

## 写文档的三条约定

1. **文头必须有状态标记**，按上面的取值写；历史文档改正文只改会误导操作的地方，其余保留并加注记。
2. **数字带口径和截止日期**；核不到的写「未核实」，不要估。
3. **端口、路径、参数只从代码和配置抄**。写完在 `infra/docker-compose.yml`、`frontend/vite.config.ts`、`backend/app/core/config.py`、`configs/` 回查；发现文档与代码不一致，改文档，别改代码（除非本次任务本来就在改代码）。