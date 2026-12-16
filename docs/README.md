# 文档索引

> 状态：现行（最后校对 2026-12-17）

这份索引管全项目的文档：哪个文件讲什么、现在还可不可信、最后一次对照代码是哪天。写新文档或改老文档前，先在这里定位，不要另起一套。

代码基线：`main` 已合并 7.0（`v7.0.0`）、7.1（`v7.1.0`）与 P2 7.2 Media / Transcribe / Lite（2026-11-20 收尾合并）；2026-12-16 此前已提交基线 `5f7b065`（7.3.0：集中版本号显示 + 面试安排/复盘助手），其前为 `e5cde73`（面试计划 RQ 队列化）、`dda9ec7`（本地超时放宽）、`04d6b5e`（项目追问与面试计划助手）。7.3.1 追加面试计划本地流式输出、120 分钟验收与窄栏 `PageTitle` 修复；7.4.0 追加生成历史、持久化日志（`interview_plan_job_logs`，迁移 `d4e5f6a7b8c9`）与超时收敛（计划 900s / JD 600s / 队列 20min）；7.5.0 追加面试资料档案（JD / 生成题库 / 考生简历独立存档，`interview_archives`，迁移 `e5f6a7b8c9d0`，见 `docs/2026-12-16-interview-plan-ai.md` 第十四节）；7.6.0 追加面试助手读屏与知识库接入（当前生成计划题目清单进入页面上下文、第 N 题定位、`get_project_status` / `search_my_interview_archives` 工具、面试教练 1.2.0，见同文档第十五节）；7.6.1 追加桌面端 P2M Desktop 1.0.1 刷新与断网白屏修复（离线页自动重连、`will-navigate`/延迟加载/`did-finish-load` 修复、前端 `AppErrorBoundary` + `preloadRecovery`）。最新工程基线 `d5de91f`：统一出题结果缓存、对象缓存 `cache_store`、版本口径 `core/versions.py`、统一事件日志 `system_event_logs`，Alembic head 推进到 `f6a7b8c9d0e1`（见 `docs/2026-12-16-cache-version-logging.md`）；其后 `e344afb` 增加聊天/面试出题快捷模型选型与外部模型预设，`aa59ca7` 增加硅基流动 embedding / rerank 共享限流、429/5xx 退避与用量估算（见 `docs/2026-12-17-model-backoff-strategy.md`）。6.0 对照线 `P2U-3.0-LangChain` 冻结在 `cae8d1b` / `v6.0.0`。

## 状态怎么读

每个文档一级标题下都有一行 `> 状态：…`，取值只有这几类：

| 标记 | 含义 | 能不能照着操作 |
|---|---|---|
| 现行 | 与当前代码一致，本次逐条核对过 | 能，直接照做 |
| 事实已核实 | 端口、路径、命令、参数都对过源码与配置 | 能 |
| 部分现行 | 主体可信，文中某些段落已标「已删 / 已改 / 历史」 | 能，但要看清标注 |
| 历史参考、历史快照、历史留档 | 某时点的事实记录，只作背景与沿革 | 不要照着操作，以现行文档为准 |

历史文档不删，过期只在文头标注 + 就地加「后续变化」注记。真要合并或归档，先写进变更清单再动。

## 全局口径（2026-11-16 定，2026-11-30 复核，2026-12-16 更新结构计数）

端口、数据量、页面数这类数字全项目只在这里和对应文档里各说一次；发现两处不一致，以代码为准并回来改索引。

### 端口与入口

2026-11-16 整体换号：`<服务前缀><两位项目号>`，固定五位；`123` 前端 Web、`124` 后端 API、`125` 数据库、`126` 缓存/中间件。P2 尾号 `02`。

| 用途 | 端口 | 说明 |
|---|---|---|
| P2 Media 前端 Web | `80`、`12302` | 同一个 nginx；`80` 是宿主 localhost 入口，P2 独占 |
| P2 Media 后端 API | `127.0.0.1:12402` | 只绑回环；对外统一走 `http://localhost/api` |
| P2 Media 前端 dev | `12322` | Vite，`/api` 代理到 `127.0.0.1:12302` |
| P2 Media PostgreSQL | `127.0.0.1:12502` | 只绑回环，Media 专用库 |
| P2 Media Redis | `127.0.0.1:12602` | 只绑回环 |
| P2 Lite 前端 Web | `12305` | profile=lite，独立 nginx；本机与 P5 并存时用 `12315` |
| P2 Lite 后端 API | `127.0.0.1:12705` | profile=lite，只绑回环；本机并存时用 `12715` |
| P2 Lite Demo 前端 Web | `12306` | 独立演示入口，登录页预填 `demo / P2Demo2026`；本机与 P6 并存时用 `12316` |
| P2 Lite Demo 后端 API | `127.0.0.1:12706` | 独立 `db_p2_demo`，只绑回环；本机并存时用 `12716` |
| Lite / Demo 共享 PostgreSQL | `127.0.0.1:12500` | `shared-postgres`，库 `db_p2` / `db_p2_demo` |
| Lite / Demo 共享 Redis | `127.0.0.1:12600` | `shared-redis`，Lite DB 1 / Demo DB 5 |
| 监控 | `127.0.0.1:12702` | 只读流水线看板，独立进程 `artifacts/pipeline-monitor/monitor_server.py`，不在 compose 里；旧 `11162` 已作废 |

已作废、不要再出现的写法：`11000+(n−1)×100` 号段、`11102` / `11112` / `11122` / `11132` / `11142` / `11162`、「backend 不映射宿主端口」。Lite / Demo 的 `12305` / `12306` 是 compose 默认值；本机全项目并存只通过 gitignored 的本地 `.env` 改为 `12315` / `12316`，文档和示例文件仍写默认值。

### 数据基线（截至 2026-11-20）

| 项 | 数量 |
|---|---|
| `videos` | 14,380 |
| `content_chunks` | 98,271（向量覆盖 100%） |
| `subtitle_segments` | 5,667,374（约 566 万） |
| 有字幕视频 | 14,160 |
| SpringBoot 视频 | 22 个（第 5 章 8 / 第 6 章 14） |

引用这些数字时带上「截至 2026-11-20」，重新统计后回来改这一张表。旧文档里的 `60,259` / `3,593,723` / `8,785` 是 2026-11-16 的历史快照，不要再当作当前基线。2026-12-17 复查更新：`videos` 14,369、`content_chunks` 98,473（缺向量 0，平均约 566 字/块，总字符 55,733,853）、`subtitle_segments` 5,664,806；模型退避文档中的向量用量估算以此为准。

### 结构计数（口径写在括号里）

- 前端页面：完整版 29 个 + Lite-only 3 个静态产品页（`ALL_PAGES` 32 个；Lite profile 保留 15 个）
- zustand store 15 个（`src/stores/` 不含 `index.ts`）；hook 14 个（`src/hooks/` 不含 `index.ts`）
- dashboard 插件 5 个（`src/plugins/`，`registry.ts` + `registerAllPlugins`）
- 后端 router 19 个（`main.py` 的 `include_router` 计数，含 `mcp` / `ops`）；service 76 个（`backend/app/services/*.py`，不含 `__init__.py`，2026-12-17 实测，含 `upstream_rate_limit.py`）；ORM 模型 40 个（`models.py` 的 `__tablename__` 计数，新增 `SystemEventLog`）；Alembic 14 个 revision（head `f6a7b8c9d0e1`）
- 测试（2026-12-17 晚核对）：`src/__tests__` 61 个文件 + `tests/contracts` 1 个 = 62 个文件 / 476 个用例；`tests/e2e` 4 个规格（本轮未重跑）；`backend/tests` 37 个 `.py` 文件（新增 `test_video_mentions.py` 5 例等）。最新完整后端基线为 2026-12-17 晚 RX 7800 XT 实测 228 passed / 2 skipped（后端全量未含随后新增的 5 例）；前端全量 62 文件 / 476 用例通过、`npm run build` 通过。多数单测仍 monkeypatch 上游，真实模型链路由独立探活与双向兜底实测覆盖。
- Compose 服务 7 个：`postgres`、`redis`、`backend`、`audio-prep`、`frontend`、`worker`、`interview-worker`；队列三条：`ai_jobs`、`background`、`interview_plan`。
- 面试题库 572 题（2026-12-17 v7.7.0）：原有 428 题（常规题 294 / 我的项目追问 56（18 个项目组）/ 手撕代码 78）+ 完整版学习题库 144 题（常规 Agent 开发 48 / 常规 Agent FDE 48 / 制造业 FDE 48）；前后端题库 JSON SHA256 前 12 位 `0bfcf2ed3833`；另有用户个人新题区（PostgreSQL，按账号隔离）运行时合并展示。

## 项目根目录的门面文档

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [README.md](../README.md) | 中文主页：能力清单、四形态入口、端口、启动方式、技术栈；已补模型快捷选型、模型退避与检索限流口径 | 现行 | 2026-12-17 |
| [README_EN.md](../README_EN.md) | 英文主页，与 README.md 同结构；同步 7.6.1 口径、模型通道与退避 / 限流链接 | 现行 | 2026-12-17 |
| [README_cn.md](../README_cn.md) | 历史长版中文说明（2026-11-20）：保留 3.0 架构 / 安全 / 会话 / 部署 callout 与 6.0 工具沿革；现行入口见 README.md | 历史留档 | 2026-11-30 |
| [backend/README.md](../backend/README.md) | 后端入口：19 路由前缀、服务分组（76 模块）、三队列与双 worker、模型退避与限流摘要、迁移双机制、环境变量、测试（35 文件） | 现行 | 2026-12-17 |
| [CHANGELOG.md](../CHANGELOG.md) | 面向用户的版本变化（现行记录以这份为准；已补 12-17 模型快捷选型、上游限流退避与文档同步） | 现行 | 2026-12-17 |
| [BUGFIXES.md](BUGFIXES.md) | 缺陷修复台账，带 commit 溯源；已补 12-17 embedding / rerank 限流修复 | 现行 | 2026-12-17 |
| [PERFORMANCE.md](PERFORMANCE.md) | 性能与规模实测记录、检索延迟、库量；已补 12-17 embedding 锁粒度与限流退避收益 | 现行 | 2026-12-17 |
| [ai-job-center-refactor-report.md](ai-job-center-refactor-report.md) | AI 任务中心那轮重构的方案与过程 | 历史参考 | 2026-11-16 |

## docs/ 目录

### 上手与排障

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [run.md](run.md) | 本机怎么起：启动菜单、端口、dev 代理、常见起不来；已补 `interview-worker` 与启动脚本缺口 | 事实已核实 | 2026-12-16 |
| [testing-workflow.md](testing-workflow.md) | 测试怎么跑、当前测试盘点与覆盖缺口（12-16 v7.6.1 基线：前端 61/463、后端 191 passed 2 skipped；12-17 后端 35 文件，新增 `test_upstream_rate_limit.py` 14 例通过，全量未重跑） | 部分现行 | 2026-12-17 |
| [frontend-build-issue.md](frontend-build-issue.md) | 一次前端构建失败的完整排查留档（坑已不存在） | 历史留档 | 2026-11-16 |

### 部署与运维

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [docker.md](docker.md) | 七服务 compose：镜像、卷、端口、健康检查、常用命令（含 `audio-prep`、`interview-worker`） | 事实已核实 | 2026-12-16 |
| [runtime-paths.md](runtime-paths.md) | 运行路径与视频库：`VIDEO_HOST_PATH`、容器 `/videos`、相对路径与跨盘挂载 | 现行 | 2026-11-16 |
| [deploy.md](deploy.md) | 部署与回滚主流程：构建、探针、HTTPS、备份恢复、排障；12-16 更新为 7 服务与面试队列说明 | 事实已核实 | 2026-12-16 |
| [deploy-tencent.md](deploy-tencent.md) | 腾讯云覆盖层：资源上限、日志轮转、配额与限流、内网 embedding | 事实已核实（容量为历史估算） | 2026-11-30 |
| [logging.md](logging.md) | 日志双通道、JSONL 字段、脱敏、logq 查询；Alembic 把 root logger 打哑的那个坑；统一事件日志 `core/event_log.py` 与 `system_event_logs` 表、管理端 `/event-logs` | 现行 | 2026-12-16 |
| [langfuse-tracing.md](langfuse-tracing.md) | Langfuse v4 追踪：自托管实例与项目、`tracing.py` 注入点、脱敏与 fail-open、真实验证脚本与双 profile 验收 | 现行 | 2026-11-30 |
| [migrations.md](migrations.md) | 迁移现状：Alembic 14 revision（head `f6a7b8c9d0e1`：出题缓存列 + `system_event_logs` + 冗余索引清理）与旧 `migrations.py` / `ensure_runtime_schema` 并存 | 事实已核实 | 2026-12-16 |
| [background-tasks.md](background-tasks.md) | 三套后台机制：`ai_jobs` 转写、`background` 通用任务、`interview_plan_jobs` + `interview_plan_job_logs` 面试计划/JD；双 worker、状态机、日志、出题缓存命中与退额度、恢复与排查 | 事实已核实 | 2026-12-16 |

### 检索与记忆

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [retrieval-metadata-design.md](retrieval-metadata-design.md) | 检索主设计：三路召回 + 加权 RRF、df 闸门、重排降级、引用链路 | 现行 | 2026-11-16 |
| [retrieval-tuning.md](retrieval-tuning.md) | 调参与 A/B 评估方法，哪些阈值结论还成立 | 部分现行 | 2026-11-16 |
| [retrieval-iteration-report.md](retrieval-iteration-report.md) | 2026-11-16 那批 demo 调参过程记录 | 历史过程记录 | 2026-11-16 |
| [memory-system-design.md](memory-system-design.md) | 记忆四层结构、压缩与抽取参数、**已知缺陷四条** | 部分现行 | 2026-11-16 |
| [data-quality-cleanup.md](data-quality-cleanup.md) | 入库到检索的四段清洗管线、去重与广告清理 | 部分现行 | 2026-11-16 |
| [storage-sync-audit.md](storage-sync-audit.md) | 前端存储矩阵：IndexedDB 双写 / 纯本地 / 后端同步各归谁 | 部分现行 | 2026-11-16 |

### 架构与工程治理

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [2026-11-20-p2-7.2-media-split.md](2026-11-20-p2-7.2-media-split.md) | P2 7.2 产品线拆分：Media 去转写、Transcribe 独立控制台、Lite 轻量 profile 与子目录扫描 / OPS_TOKEN | 现行发布记录（Lite 已并入 main） | 2026-11-20 |
| [2026-11-20-p2-7.2-lite.md](2026-11-20-p2-7.2-lite.md) | P2 Lite 边界、共享 2GB PG / Redis 分库分前缀、Lite 构建与内存验收（实测 189.8 MiB）、独立 Demo 入口与预填账号 | 现行 | 2026-11-20 |
| [2026-11-20-7.1-workbench.md](2026-11-20-7.1-workbench.md) | 7.1 灵境工作台：健康检查、侧栏排序、笔记三栏、插件版本台账 | 现行发布记录 | 2026-11-20 |
| [2026-11-21-7.0-framework-overhaul.md](2026-11-21-7.0-framework-overhaul.md) | 7.0 框架级重构：monorepo、配置资产版本库、发布与回退 | 现行发布记录 | 2026-11-21 |
| [2026-11-20-6.0-smartagents-release.md](2026-11-20-6.0-smartagents-release.md) | 6.0 SmartAgents 发布说明：工具与模型解耦、HITL 写动作、审计与撤回 | 历史发布记录（对照线保留） | 2026-11-20 |
| [project-structure.md](project-structure.md) | 目录树与结构计数（第一节现状；后面几节是未执行的重构提案） | 部分现行 | 2026-11-16 |
| [tool-skills-governance.md](tool-skills-governance.md) | 工具与 Skill 治理：21 个 `ToolSpec`、11 个完整能力包 / 8 个 Lite 能力包、意图路由（含 `web-search`）、预算/超时/熔断、MCP 联网搜索接入流程 | 现行 | 2026-12-17 |
| [2026-11-16-端口号段规划.html](2026-11-16-端口号段规划.html) | 五位端口号段规划页：前缀规则、P2 与各项目分配表、已作废写法 | 现行 | 2026-11-16 |
| [maintainability.md](maintainability.md) | 分层与依赖方向、坏味道清单、已修与未修技术债 | 部分现行 | 2026-11-16 |
| [security-audit.md](security-audit.md) | 两轮安全审计：Cookie/CSRF、五档限流、安全头、SSRF、遗留项复核表 | 历史审计记录（已复核） | 2026-11-16 |
| [lessons.md](lessons.md) | 踩过的开关、鉴权、并发类教训；12-16 追加第六节阈值与后台任务经验 | 现行 | 2026-12-16 |
| [codex-improvements.md](codex-improvements.md) | 早期结构拆分与编码约定的改进清单 | 部分现行 | 2026-11-16 |
| [multi-user-report.md](multi-user-report.md) | 多用户隔离的诊断报告与越权结论 | 历史诊断报告 | 2026-11-16 |
| [release-3.0.0-beta.md](release-3.0.0-beta.md) | 3.0.0-beta 发布记录、破坏性变更与升级步骤 | 历史发布记录 | 2026-11-16 |
| [PR-design-system.md](PR-design-system.md) | 设计系统重构 PR 记录，颜色变量化方案仍现行 | 历史 PR 记录 | 2026-11-16 |
| [2026-11-15-3.0-architecture.md](2026-11-15-3.0-architecture.md) | 3.0 架构重构快照与决策过程 | 历史架构快照 | 2026-11-16 |
| [mcp.md](mcp.md) | 笔记 AI 与 MCP HTTP/stdio 接入、工具清单（含只读 `web_search`）、写操作确认约定 | 现行 | 2026-12-16 |
| [config-tuning-playbook.md](config-tuning-playbook.md) | 配置与阈值调优手册：8 类可调参数、P2 当前超时/重试/队列/缓存/检索/存储预算表、**模型退避与上游限流预算**、出题缓存与对象缓存旋钮、11 条硬经验、上线检查清单 | 现行 | 2026-12-17 |
| [versioning.md](versioning.md) | 产品版本号规则：`frontend/package.json` 单一来源、`core/versions.py` 统一版本口径（产品 / 缓存 schema / 日志 / 出题提示词 / 结果结构）、semantic version 升级约定、构建戳与页面显示位置 | 现行 | 2026-12-16 |
| [2026-12-16-cache-version-logging.md](2026-12-16-cache-version-logging.md) | 出题结果缓存、统一对象缓存 `cache_store`、出题指纹与命中退额度、数据库索引清理与 `system_event_logs`、版本口径与管理端 `/versions` / `/event-logs` / `/cache/*`；12-17 补记模型路由指纹含快捷选型 `llmProvider / llmModel` | 现行 | 2026-12-17 |
| [2026-12-17-question-bank-new-area-discussion.md](2026-12-17-question-bank-new-area-discussion.md) | 题库「新题区」与管理方案讨论稿：现状/截断隐患、PostgreSQL 混合表设计、分类维度、引用子表、JSON 与关系表对比、导入/搜索/缓存版本衔接；第八节记录已落地的新题收藏区与三类内置完整版学习题库（572 题），编辑/下架/引用子表/老题迁库仍待后续 | 讨论稿 + 落地记录 | 2026-12-17 |
| [adr/0002-note-ai-and-mcp.md](adr/0002-note-ai-and-mcp.md) | 笔记 AI 无状态边界、动作确认、MCP 注册表与双传输决策 | 现行 | 2026-11-19 |

### 2.x 历史报告与路线

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [2026-05-11-2.5-technical-report.md](2026-05-11-2.5-technical-report.md) | 2.5 技术报告 | 历史参考 | 2026-11-16 |
| [2026-05-11-2.6-technical-report.md](2026-05-11-2.6-technical-report.md) | 2.6 技术报告 | 历史参考 | 2026-11-16 |
| [2026-05-12-2.7-technical-report.md](2026-05-12-2.7-technical-report.md) | 2.7 技术报告 | 历史参考 | 2026-11-16 |
| [2026-05-13-2.91-technical-report.md](2026-05-13-2.91-technical-report.md) | 2.91 技术报告 | 历史参考 | 2026-11-16 |
| [2026-05-16-2.92-technical-report.md](2026-05-16-2.92-technical-report.md) | 2.92 技术报告 | 历史参考 | 2026-11-16 |
| [2026-05-16-2.93-technical-report.md](2026-05-16-2.93-technical-report.md) | 2.93 技术报告 | 历史参考 | 2026-11-30 |
| [changelog.md](changelog.md) | 2.5–2.92 详细变更记录（现行变更看根 [CHANGELOG.md](../CHANGELOG.md)） | 历史参考 | 2026-11-16 |
| [2.6-roadmap.md](2.6-roadmap.md) | 2.6 路线图，各条已补「已完成 / 待做 / 部分推进」复核状态 | 部分现行 | 2026-11-16 |
| [next-improvement-todo.md](next-improvement-todo.md) | 待改进清单，已勾项对照代码核实 | 部分现行 | 2026-11-16 |
| [today-fixes-and-pitfalls.md](today-fixes-and-pitfalls.md) | 2026-05-10～05-14 的踩坑合集，仍适用的按主题保留 | 部分现行 | 2026-11-16 |

### PR 记录

PR 目录自己有索引，从这里进入即可，不再重复列一份：[pr/README.md](pr/README.md)（PR-001 安全加固 / PR-002 会话 Cookie / PR-003 存储治理 / PR-004 学习路径）。

### 专题与留档

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [project-story.html](project-story.html) | 可直接打开的项目故事页：来龙去脉、架构、检索与记忆怎么长出来的 | 现行复盘页 | 2026-11-16 |
| [demo-video-script.md](demo-video-script.md) | 旧版演示视频脚本，保留作对照；新脚本见 `demo/` | 部分现行 | 2026-11-16 |
| [theme-import-export.md](theme-import-export.md) | 主题导入导出的 JSON 格式与校验规则 | 现行 | 2026-11-16 |
| [todo-reminder-input-rules.md](todo-reminder-input-rules.md) | 待办快捷输入与提醒规则，解析器已落地 | 部分现行 | 2026-11-16 |
| [2026-11-19-补充录播目录记录.md](2026-11-19-补充录播目录记录.md) | 尚硅谷补充录播（NLP / 移动课程）目录与处理决定：暂缓，不进 AI 转写队列 | 部分现行（暂缓项） | 2026-11-19 |
| [2026-11-19-bugfix-log.md](2026-11-19-bugfix-log.md) | 2026-11-19 故障修复日志（`P2U-3.0-LangChain` @ `bfac078` 时点） | 历史留档 | 2026-11-19 |
| [folder-checkbox-filter-fix.md](folder-checkbox-filter-fix.md) | 文件夹勾选筛选的修复记录（已落地） | 历史参考 | 2026-11-16 |

### 演示与腾讯云

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [demo/README.md](demo/README.md) | 演示素材包入口：先看哪个、边界、三条动线 | 现行 | 2026-11-30 |
| [demo/product-demo.html](demo/product-demo.html) | 单文件产品演示页：功能与亮点、4 张实拍截图 WebP 内嵌、交互式三路检索、架构与边界（不含讲稿） | 现行 | 2026-11-30 |
| [demo/product-demo-qwen3-8b.html](demo/product-demo-qwen3-8b.html) | Qwen 重制版产品演示页（模型标注 qwen3-8b）：本地 qwen3-8b 写文案 + 本地装配校验，深蓝琥珀暗色编辑风、明暗切换 | 现行 | 2026-11-30 |
| [demo/product-demo-qwen4-max.html](demo/product-demo-qwen4-max.html) | 产品演示页 · qwen4-max 标注版：工程规格书浅色风、左侧编号目录、检索通道检视器与融合 trace 示意 | 现行 | 2026-11-30 |
| [demo/architecture-demo.html](demo/architecture-demo.html) | 单文件可交互架构页：5 个视角、动画、明暗主题、实拍截图（3.0 时点，数字已旧） | 历史参考 | 2026-11-30 |
| [demo/highlights.md](demo/highlights.md) | 8 个亮点：一句话、证据、讲法、不要说过头 | 现行 | 2026-11-16 |
| [demo/demo-script.md](demo/demo-script.md) | 8 分钟逐字稿 + 60 秒/3 分钟压缩版 + 录屏检查 | 现行 | 2026-11-16 |
| [demo/evaluation.md](demo/evaluation.md) | 2026-11-16 这轮测试、构建、Lint、E2E 结果与未覆盖项（测试基线已变，现行盘点见 testing-workflow.md） | 历史留档 | 2026-11-30 |
| [demo/diagrams.md](demo/diagrams.md) | 5 张 Mermaid 架构图 + 端口资源表 | 现行 | 2026-11-16 |
| [tencent-cloud-ready-demo.md](tencent-cloud-ready-demo.md) | 腾讯云轻量假演示：规格、启动、预置数据、边界 | 演示方案 | 2026-11-16 |
| [tomorrow-worker-batch.md](tomorrow-worker-batch.md) | 2026-11-17 本机 worker 全天批处理：队列顺序、向量化判断、雪碧图与转写边界（一次性计划，已执行完） | 历史留档 | 2026-11-30 |

### 面试材料（基线 2026-12-13，2026-12-16/17 增补）

| 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [interview/index.html](interview/index.html) | 单文件面试页：原 12 节 + 02B 出题 Agent 功能架构、02C 真实面试双机位规划（明确标规划/讨论稿）；顶部为 `P2 7.6.1` 12-17 更新；明暗主题、打印、手机端图容器横滑 | 现行 | 2026-12-17 |
| [interview/demo-prep.html](interview/demo-prep.html) | 单文件演示面试准备页：8 分钟计时路线、逐场景动作与话术、16 条追问、数字口径与翻车预案（内部使用，不投屏） | 现行 | 2026-11-30 |
| [interview/demo-prep-qwen3-8b.html](interview/demo-prep-qwen3-8b.html) | Qwen 重制版演示准备页（模型标注 qwen3-8b）：纸感飞行检查单风格，计时台 / 检查单 / 8·3·1 路线 / 16 追问搜索（内部使用，不投屏） | 现行 | 2026-11-30 |
| [interview/demo-prep-qwen4-max.html](interview/demo-prep-qwen4-max.html) | 演示准备页 · qwen4-max 标注版：暗色 mission-control runbook，八段计时、检查单、路线、16 追问、雷区与预案（内部使用，不投屏） | 现行 | 2026-11-30 |
| [interview/01-project-evidence.md](interview/01-project-evidence.md) | 证据地图 E-01～E-39：结论、证据、文件行号、可讲边界；文末有 12-16 与 12-17 增补（§7：出题 Agent、428 题 JSON 现状与 PostgreSQL 题库建表讨论稿、真实面试规划；规模 40 模型 / 20 路由 / 20 工具 / 62 前端文件 476 用例） | 部分现行 | 2026-12-17 |
| [interview/02-project-walkthrough.md](interview/02-project-walkthrough.md) | 8 步领读 + Mermaid（已更新 20 路由 / 40 模型 / 20 工具 / interview_plan 队列）；§9 专讲出题 Agent、题库建表方案（未实施）与真实面试路线 | 现行 | 2026-12-17 |
| [interview/03-interview-script.md](interview/03-interview-script.md) | 30 秒开场、STAR、六主题展开与追问准备；增设出题 Agent 与真实面试线专节、Q11–Q13，速记与测试口径已同步 12-17 | 现行 | 2026-12-17 |
| [interview/04-test-and-evaluation.md](interview/04-test-and-evaluation.md) | 测试与评估记录：12-13 历史快照 + 12-16 增补 + §8.4 限流/选型 + §8.5 视频链接修复、前端 62 文件 / 476 用例、后端口径与题库/面试线文档口径 | 部分现行 | 2026-12-17 |
| [interview/05-hardening-plan.md](interview/05-hardening-plan.md) | 安全现状、已知缺口与按优先级的加固计划 | 现行 | 2026-11-30 |

### 评估与专项报告

| 目录 / 文件 | 用途 | 状态 | 最后校对 |
|---|---|---|---|
| [eval/](eval/) | 检索评估资产：`p2_retrieval_cases.json`、`p2_retrieval_eval.py`、结果 JSON 与 2.94 评估报告 | 现行 | 2026-11-16 |
| [2026-12-13-qwen4-local-offline-eval.md](2026-12-13-qwen4-local-offline-eval.md) | P2 切本机 Strata Qwen4 的离线评估：16K 稳定性、延迟、工具路由、RAG 退化与测试结果 | 现行 | 2026-12-13 |
| [2026-12-13-lmstudio-qwen4-3070ti-report.md](2026-12-13-lmstudio-qwen4-3070ti-report.md) | P2 切 LM Studio Qwen4 + bge-m3 的 3070 Ti 8G / 48G 实测（12-13 时点；12-16 已切回 Strata 47832） | 历史参考 | 2026-12-16 |
| [2026-12-13-dual-llm-runtime.md](2026-12-13-dual-llm-runtime.md) | P2 双 LLM 网络：本地 Qwen4 + 外部 DeepSeek V4.1 的切换、独立参数、降级提示与验收；第十一节补 12-16 超时与队列变化；第十二节补 12-17 快捷选型、生产库实测值（12-17 晚 `local_first`，`local_only` 保留版本 `df6b8b05`；外部 `deepseek-v4.1-flash-1017`）与退避链接 | 部分现行 | 2026-12-17 |
| [2026-12-16-local-llm-presets-report.md](2026-12-16-local-llm-presets-report.md) | 本地 Strata 下全量测试与双通道参数版本：字段隔离、密钥策略、验收与风险；第 9 节更正测试数与超时默认 600；第 10 节补 12-17 检索模型、快捷选型与退避 | 部分现行 | 2026-12-17 |
| [2026-12-16-interview-question-bank-refresh.md](2026-12-16-interview-question-bank-refresh.md) | 面试题库拆成三条线的过程记录（390→422→428）；现行分布见第 9 节：428 题 / 18 项目组 / SHA `e4396203b49a` | 部分现行 | 2026-12-16 |
| [2026-12-16-interview-bank-blog-update.md](2026-12-16-interview-bank-blog-update.md) | 面试题库并入博客 32 题和新项目追问的记录；文末更正为 428 题与最新测试口径 | 部分现行 | 2026-12-16 |
| [2026-12-16-interview-plan-ai.md](2026-12-16-interview-plan-ai.md) | AI 模拟面试计划与 JD：三步生成、简历解析、薪资校准、界面与实测；第十至十三节补本地超时放宽、RQ 队列化、本地流式输出、120 分钟 20 题验收与 v7.4.0 生成历史/日志/超时收敛；第十四节 v7.5.0 资料档案；第十五节 v7.6.0 助手读屏与知识库；第十六节出题缓存与退额度、统一版本/事件日志与索引清理；第十八至二十节模型快捷选型、显式单通道与 12-17 退避口径；第二十一至二十二节外部模型分段出题与生成题加入题库；第二十三节 v7.7.0 超全学习版、三类内置完整版题库（572 题）与分段续写 | 现行 | 2026-12-17 |
| [2026-12-16-cache-version-logging.md](2026-12-16-cache-version-logging.md) | 出题缓存指纹与 TTL、`cache_store` 接口与容量/降级、`interview_plan_jobs` 新列与 `system_event_logs`、冗余索引清理、`versions.py` 口径、事件日志与管理接口、验证部署 | 现行 | 2026-12-17 |
| [2026-12-16-ai-interview-platform-architecture.md](2026-12-16-ai-interview-platform-architecture.md) | AI 全自动面试平台的产品计划与技术架构：简历收集、飞书排期、双机位、动态题库、评分分析、数据模型、ADR 与风险；12-17 同步模型退避 / LLM Gateway 口径 | 方案评审稿 | 2026-12-17 |
| [2026-12-16-interview-schedule.md](2026-12-16-interview-schedule.md) | 面试安排与复盘助手：两条新表与迁移 `b2c3d4e5f6a7`、7 个接口、`schedule_items` 周历联动、复盘与下一轮预填、规则版复盘助手与验证基线 | 现行 | 2026-12-16 |
| [2026-12-16-siliconflow-rate-limit.md](2026-12-16-siliconflow-rate-limit.md) | 硅基流动 embedding / reranker 官方限流口径、客户端 RPM/TPM 滑动窗口、429/5xx 退避与共享冷却、环境变量与每日用量估算；第 6 节对照整体模型退避策略 | 现行 | 2026-12-17 |
| [2026-12-17-model-backoff-strategy.md](2026-12-17-model-backoff-strategy.md) | **模型退避策略总章**：LLM 九类错误分类、provider 节流与共享冷却、指数退避 / 429 `Retry-After` / 总预算、跨通道与显式单通道规则、各业务调用矩阵、embedding / rerank 上游限流、配置 / 日志 / 已知边界 | 现行 | 2026-12-17 |
| [2026-12-17-local-llm-full-test-7800xt.md](2026-12-17-local-llm-full-test-7800xt.md) | **RX 7800 XT 全量实测记录**：v7.6.1 / `bab276a`；后端 228 passed / 2 skipped、前端 61 文件 / 469 用例、真实模型与检索探活、本地↔外部双向兜底验证、已保存的 `local_first` 参数与版本 `aec4a760` | 现行 | 2026-12-17 |
| [reports/](reports/) | 2026-11-17 专项报告 12 份：DB 索引清理、多用户架构复核、性能审计、字幕清洗 / 重转写、向量版本 | 历史参考 | 2026-11-17 |

### 变更与校对记录

| 文件 | 用途 | 状态 |
|---|---|---|
| [docs-refresh-2026-12-17.md](docs-refresh-2026-12-17.md) | 2026-12-17 文档同步：模型快捷选型、模型退避策略总章、SiliconFlow embedding/rerank 限流、解释材料更新与口径依据；第 7 节为面试材料 P2 口径全量复核（项目档案/默认简历改为三路召回 + 加权 RRF + 重排，去掉 FTS5/五种路由旧描述） | 现行 |
| [docs-refresh-2026-12-16.md](docs-refresh-2026-12-16.md) | 2026-12-16 全量文档校对：调优手册新建、双 LLM/题库/面试计划/队列文档更新、仍未改动的历史文件与已知缺口；同日晚补充缓存/版本/日志优化后的文档同步 | 现行 |
| [docs-refresh-2026-11-30.md](docs-refresh-2026-11-30.md) | 2026-11-30 全仓校对：断链、工具计数、端口口径、索引缺口与历史标记的逐文件清单 | 现行 |
| [docs-refresh-2026-11-16.md](docs-refresh-2026-11-16.md) | 2026-11-16 全量文档校正的变更清单：逐文件改了什么、依据哪行代码、哪些留待确认 | 历史参考 |

## 写文档的三条约定

1. **文头必须有状态标记**，格式见上表；历史文档改正文只改会误导操作的地方，其余保留原叙述并加注记。
2. **数字带口径和截止日期**。「60,259 条」要写成「截至 2026-11-16，`content_chunks` 60,259 条」；核不到的写「未核实」，不要估。
3. **端口、路径、参数只从代码和配置抄**。写完在 `docker-compose.yml`、`vite.config.ts`、`settings` 里各回查一遍；发现文档和代码不一致，改文档，别改代码。
