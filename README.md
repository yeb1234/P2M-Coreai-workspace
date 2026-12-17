<p align="center">
  <img src="docs/assets/brand/p2-mark.png" width="84" alt="P2 灵境工作台">
</p>

<h1 align="center">P2 · 灵境工作台</h1>

<p align="center">
  <strong>把视频、笔记、待办、日历、专注和 AI 助手放进一个本地优先的学习工作台</strong><br>
  视频学习 · 学习路径 · 时间管理 · 可治理 Agent · 独立转写控制台 · 轻量 Lite
</p>

<p align="center">
  中文 · <a href="README_EN.md">English</a> ·
  <a href="docs/releases/2026-11-20-p2-7.2-media-split.md">架构与拆分</a> ·
  <a href="docs/README.md">文档索引</a>
</p>

![P2 运行时架构](docs/assets/architecture.svg)

## 项目简介

P2 不是一个“课程收藏夹”。它把本地视频、字幕、笔记、待办、日历、番茄钟、时间中心和 AI 助手收进同一个工作台，再把字幕和语义块变成可检索、可引用的学习证据，让学习路径能绑定视频库里真实存在的视频。

当前主线为 **P2 7.7.3**，同一套仓库提供四种使用形态：

| 形态 | 默认入口 | 定位 |
|---|---|---|
| **P2 Media** | `80` / `12302` | 主站：视频浏览、字幕阅读、搜索、笔记、工作台、学习路径与 AI 助手 |
| **P2 Transcribe** | `127.0.0.1:12703` | 本机控制台：扫描视频目录、批量转写 / 补总结、暂停队列、观察 worker |
| **P2 Lite** | `12305` / `12705` | 2GB 目标轻量 profile：保留 Agent、题目、笔记、待办、日历，裁掉视频、向量与 worker |
| **P2 Lite Demo** | `12306` / `12706` | 独立演示库与预置样例数据，登录页预填 `demo / P2Demo2026` |

本机同时运行 P5 / P6 时，Lite 用 `12315` / `12715`，Lite Demo 用 `12316` / `12716`。端口只改各自本地 `.env`，不动 Compose 默认值。

数据基线（2026-12-17 实测）：`videos` 14,369；`content_chunks` 98,473（缺向量 0）；`subtitle_segments` 5,664,806。

## 界面预览

<p align="center">
  <img src="docs/demo/assets/01-dashboard.png" width="49%" alt="工作台：待办、日历、番茄与最近笔记">
  <img src="docs/demo/assets/02-video-library.png" width="49%" alt="IT 视频站：文件夹导航与继续观看">
</p>

<p align="center">
  <img src="docs/demo/assets/03-learning-path.png" width="49%" alt="学习路径：目标、投入与真实视频步骤">
  <img src="docs/demo/assets/04-chat-history.png" width="49%" alt="灵境小助手：对话历史与学习建议">
</p>

## 主要能力

- **视频学习**：本地视频库、文件夹导航、继续观看、字幕阅读、AI 总结；搜索分“标题 / 文件夹”和“字幕内容”两种模式。主站只读取已有字幕和总结，不再承担扫描或转写入口。
- **学习路径**：按画像、目标岗位、期限和每周投入生成分步路径；每一步绑定视频库里真实存在的视频，可直接跳转，进度也会被对话 Agent 读取。
- **学习轨迹**：等级、本周对比、连续天数、成就徽章和 90 天热力图。
- **日常工作台**：待办、月历 / 周历、番茄钟、时间中心、便签与 Markdown 笔记；左侧插件导航可按工作流展开。
- **灵境小助手**：LangGraph ReAct Agent，SSE 流式输出，支持中止生成；21 个受治理工具覆盖检索片段、搜视频、看画像、查路径、推荐视频、搜索和保存笔记、安排日历、创建 Todo、面试题库/知识库/项目状态/个人面试档案与联网搜索（百炼 WebSearch MCP，返回标题/URL 并标注外部不可信来源）。面试页助手能读取当前生成计划的题目清单，直接定位“第二题咋回事”这类指代。
- **面试 Agent / 出题 Agent**：静态题库共 723 题——原有 428 题（常规题 294 / 我的项目追问 56，按 18 个项目归组 / 手撕代码 78）+ 四类完整版学习题库 295 题（常规 Agent 开发 93 / 常规 Agent FDE 80 / 制造业 FDE 86 / 本地大模型与端侧部署 36）；另有按账号隔离的个人新题区（PostgreSQL，运行时合并展示，支持星标收藏与加入题库）。支持本地/外部模型快捷出题与 AI 生成 JD、模拟面试计划（联网检索 + 个人题库参考 + 本地上传简历解析），长任务走独立 `interview_plan` RQ 队列，刷新页面可恢复进度与结果；120 分钟 20 题与不限题数的完整版学习模式并存，外部分段生成带后半段主题避重、60–80 字主问与 `followUps` 追问约束。计划/JD 生成历史按账号隔离保存，可查看结果、复用参数、展开持久化生成日志与删除；「资料档案」面板独立存档 JD、生成题库与考生简历；面试助手接入项目状态知识库与个人档案检索。新增「面试安排」标签页：关联 JD 与轮次（含高层领导/老板出席标记）、自动联动周历、面试后写复盘并一键安排下一轮，附确定性规则版复盘助手（不耗 AI 额度）。
- **工具契约与模型通道解耦**：意图只决定本轮工具集，工具仍由统一注册表、预算、超时、熔断和审计层执行；本地 LLM（Strata `qwen4-35b-a3b-gsq-rco-q3_k_xxs`，2026-12-17 压测通过）与外部 LLM（默认端砚 `deepseek-v4.1-flash-1017`）双通道可按策略兜底切换，聊天与面试出题支持快捷选择本地/外部及具体模型（显式选型严格单通道），支持按通道隔离的参数版本，工具契约和权限边界不变。统一错误分类、指数退避、429/`Retry-After`、总预算与跨通道降级见 [模型退避策略](docs/architecture/2026-12-17-model-backoff-strategy.md)。
- **写动作可确认、可撤回**：保存笔记、日历事件和 Todo 由 LangGraph `interrupt` 弹出确认卡，确认后才写库；每轮最多 1 个写动作，写入后生成回执，可在消息里撤回。
- **记忆与检索**：四层记忆（原始消息、会话摘要、长期记忆、用户档案 KV）；检索走词法 `pg_trgm + ILIKE`、HNSW 向量（SiliconFlow `BAAI/bge-m3`，1024 维）和视频级元数据三路召回，加权 RRF 融合后再用 SiliconFlow `BAAI/bge-reranker-v2-m3` 重排；embedding / rerank 有客户端 RPM+TPM 滑动窗口、429 退避与共享冷却，失败分别降级纯词法或 LLM listwise，详见 [硅基流动限流配置](docs/architecture/2026-12-16-siliconflow-rate-limit.md)。
- **配置与治理**：提示词、检索、向量、LLM 路由、数据库策略和工具治理共 7 个配置资产纳入 PostgreSQL 原生版本库，支持提交、分支、标签、diff、合并、回滚、发布与审计。
- **Lite / Lite Demo**：独立 profile，不导入视频、分类、AI 任务、检索、学习路径、观看事件和 ops 七组路由；不建向量表、不启动视频扫描与 embedding 预热，适合 2GB 级共享数据底座。

## 系统架构

前端是 React 单页应用，由 nginx 提供静态资源并把 `/api` 同源反代到 FastAPI。后端负责鉴权、业务 API、SSE、Agent 编排、Ops 控制面和 MCP；PostgreSQL 17 + pgvector 同时承载业务数据与向量；Redis + RQ 承担异步任务，主 worker 执行转写、分块、向量化与总结，独立 `interview-worker` 消费面试计划/JD 队列。模型侧支持本地 Strata（OpenAI-compatible）与外部 DeepSeek 通道，统一做错误分类、provider 节流、指数退避、预算控制与按策略跨通道降级；检索侧 embedding / rerank 走 SiliconFlow 并由独立的上游限流器保护。

| 组件 | 职责 |
|---|---|
| `frontend` | React 19 + Vite；页面、插件、状态与 API 客户端；nginx 静态托管与 `/api` 反代 |
| `backend` | FastAPI；JWT / 多用户身份、业务 API、SSE、Agent、MCP、Ops API、健康检查 |
| `postgres` | PostgreSQL 17 + pgvector；视频、字幕、语义块与向量、笔记、待办、日历、记忆、任务和审计 |
| `redis` | Redis 7 + RQ；`ai_jobs` / `background` / `interview_plan` 三条队列、缓存、限流与任务状态 |
| `audio-prep` | 常驻音频预处理 poller（ffmpeg 抽 WAV），把 CPU 预处理与 GPU/Whisper 转写分工 |
| `worker` | 复用后端镜像的 `SimpleWorker`；转写、分块、向量化、总结等 `ai_jobs` / `background` 任务 |
| `interview-worker` | 面试计划 / JD 专用队列消费者，单独消费 `interview_plan`，与转写长任务互不堵塞 |
| 模型通道 | 本地 Strata Qwen4 / 外部 DeepSeek V4.1 Flash；聊天/面试出题可快捷选型，`auto` 按策略切换、显式选型严格单通道；参数版本按通道隔离 |

**P2 Transcribe 是控制面，不是第二套数据面。** 它通过 `X-Ops-Token` 调用 `/api/ops`，与主站共用同一套 `videos`、`ai_jobs`、RQ 队列和 worker；主站只负责浏览和检索。更完整的请求链路、检索策略、模型退避与部署形态见 [7.2 产品线拆分](docs/releases/2026-11-20-p2-7.2-media-split.md)、[检索与元数据设计](docs/architecture/retrieval-metadata-design.md)、[模型退避策略](docs/architecture/2026-12-17-model-backoff-strategy.md) 与 [部署文档](docs/operations/deploy.md)。

## 技术栈

| 模块 | 技术 |
|---|---|
| 前端 | React 19.2、TypeScript ~6.0、Vite 8、react-router-dom 7（HashRouter） |
| UI / 状态 | Tailwind CSS 3.4、lucide-react、Zustand 5、IndexedDB / Dexie 4 |
| 后端 | FastAPI 0.115、SQLAlchemy 2.0.36、Alembic 1.13.3、psycopg3、pgvector、Pydantic 2.9、PyJWT 2.9 |
| Agent / LLM | langchain-core 1.x、langchain-openai 1.x、langgraph 1.x、LM Studio / OpenAI-compatible API |
| 数据 / 队列 | PostgreSQL 17 + pgvector、Redis 7、RQ 1.16 |
| 视频 / AI | ffmpeg、Faster-Whisper 1.0.3、whisper.cpp |
| 测试 | Vitest 4、jsdom、Playwright 1.57；后端 pytest |

## 快速开始

前置：Docker Desktop 或 Docker Engine + Compose；至少准备一份 `.env`。

```bash
cp .env.example .env
# 至少填写 POSTGRES_PASSWORD、JWT_SECRET（>= 32 字符）
# 使用外部 LLM 时再填 EXTERNAL_LLM_API_KEY
```

Windows 双击 `ops\start.bat`，菜单选择：

- `[1]` 全套：`postgres + redis + backend + audio-prep + worker + interview-worker + frontend`（转写、索引与面试计划后台任务用这个）
- `[2]` 仅页面：`postgres + redis + backend + frontend`，不起 worker（面试计划、转写、索引任务只入队不消费）
- `[7]` 全停（数据卷保留）

命令行（WSL / macOS / Linux）：

```bash
./ops/start.sh            # 完整（含 AI worker）
./ops/start.sh web        # 只要页面，不起 worker
./ops/start.sh stop       # 全停，数据卷保留
./ops/start.sh status     # 容器状态 + 探针
```

也可以直接用 Compose：

```bash
docker compose --env-file .env -f infra/docker-compose.yml up -d
```

启动后访问 `http://localhost` 或 `http://localhost:12302`。更细的排障和开发路径见 [docs/guides/run.md](docs/guides/run.md)。

## 端口

端口按 `<服务前缀><两位项目号>` 分配，P2 尾号 `02`。

| 端口 | 用途 |
|---|---|
| `80` / `12302` | P2 Media 前端 Web；nginx 静态页面 + `/api` 反代 |
| `127.0.0.1:12402` | 后端 API 回环口；对外仍走 `http://localhost/api` |
| `127.0.0.1:12502` | PostgreSQL；只绑回环 |
| `127.0.0.1:12602` | Redis；只绑回环 |
| `127.0.0.1:12702` | 只读流水线监控（独立进程，不走 compose） |
| `127.0.0.1:12703` | P2 Transcribe 控制台 |
| `12322` | Vite 开发服务器；`/api` 代理到 `12302` |
| `12305` / `12705` | P2 Lite 前端 / API |
| `12306` / `12706` | P2 Lite Demo 前端 / API |

`worker` 不暴露宿主端口；后端容器内监听 `8000`，宿主只映射回环 `12402`。

## 项目结构

```text
SiteYeb/
  frontend/             React 前端、页面、插件、状态、契约测试与 e2e
  backend/              FastAPI 应用、Agent、检索、迁移、pytest
  configs/              提示词、检索 / 向量 / LLM / 数据库 / 工具治理配置
  infra/                主 Compose、Lite / Demo、nginx、HTTPS / GPU / 云部署
  ops/                  启动、停止、诊断、日志与备份脚本
  artifacts/            demo、监控、设计稿等展示物
  data/                 视频库、模型、日志、缓存等运行时数据（默认不入库）
  docs/                 文档中心（见 docs/README.md）
    guides/             上手、测试、迁移、日志、配置调优与版本规则
    architecture/       架构、模型退避、检索、记忆、工具治理与目录规约
    operations/         部署、Docker、云主机、追踪与安全审计
    interview/          面试计划、题库、安排复盘与面试材料
    quality/            性能、缺陷台账、实测记录与交付审计
    releases/           版本发布与阶段记录
    archive/            历史报告与旧提案
    assets/             README 架构图与品牌标识
    demo/assets/        README 界面截图与演示录像
```

## 测试与构建

```bash
cd frontend
npm test
npm run build
npm run test:e2e

cd ../backend
python -m compileall app
pytest
```

当前测试基线（2026-12-17 v7.7.3）：前端 **62 个文件 / 479 个用例通过**，`npm run build` 通过；后端最新完整基线为 RX 7800 XT 实测 **228 passed / 2 skipped**（隔离测试库 + Redis DB 1，早于之后新增的回归用例），v7.7.3 定向回归 48 passed；后端全量套件包含实时探活/外部依赖用例，本轮未跑完，不宣称全量通过。测试盘点与缺口见 [测试工作流](docs/guides/testing-workflow.md)。Lite 4 路并发 Agent 峰值约 189.8 MiB 为 2026-11-20 历史实测数据。

## 治理与排障

- **配置资产版本库**：设置 → 配置资产，或 `/asset-registry.html`；7 个文本资产支持编辑、提交、分支、标签、diff、合并、回滚、发布和审计。密钥仍只从 `.env` 读取。
- **MCP**：`POST /api/mcp`，JSON-RPC 2.0，登录态与站点一致；Lite profile 下工具清单按能力边界过滤。
- **只读诊断**：`bash ops/scripts/diagnose.sh` 输出容器、探针、PG 锁等待、worker 注册、nginx 错误和最近日志。
- **按请求查日志**：`bash ops/scripts/logq.sh req <request_id>`；错误聚合用 `logq.sh errors --since 1h`。

## 文档

- [文档中心](docs/README.md)
- [项目结构与目录规约](docs/architecture/project-structure.md)
- [商业交付级结构审计（2026-12-17）](docs/quality/2026-12-17-delivery-structure-audit.md)
- [参与开发与交付](CONTRIBUTING.md) · [安全策略](SECURITY.md)
- [运行说明](docs/guides/run.md)
- [Docker 与容器组成](docs/operations/docker.md)
- [部署说明](docs/operations/deploy.md)
- [测试工作流](docs/guides/testing-workflow.md)
- [配置与阈值调优手册](docs/guides/config-tuning-playbook.md)
- [后台任务与队列](docs/guides/background-tasks.md)
- [出题缓存、版本口径与事件日志](docs/architecture/2026-12-16-cache-version-logging.md)
- [版本号规则](docs/guides/versioning.md)
- [日志规范](docs/guides/logging.md)
- [MCP 与笔记 AI](docs/guides/mcp.md)
- [性能记录](docs/quality/PERFORMANCE.md)
- [缺陷修复记录](docs/quality/BUGFIXES.md)
- [更新日志](CHANGELOG.md)

## 使用边界

P2 目前定位为个人、家庭和小团队在可信局域网里使用的内部工具，不是开箱即用的公网 SaaS。直接暴露到公网前，至少需要补上 HTTPS、访问控制、账号与权限策略、数据备份、视频目录权限隔离，以及 AI 接口的额度、日志和审计。

> 历史说明：根目录 `README_cn.md` 是 2026-11-20 的旧版中文副本，保留用于兼容旧链接；最新内容以本 `README.md` 为准。

## License

[MIT](LICENSE)
