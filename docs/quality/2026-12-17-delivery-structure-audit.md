# 商业交付级文档与仓库结构审计（2026-12-17）

> 状态：现行（本次审计与治理记录；docs-only，不改运行时代码、不升产品版本，当前版本仍为 7.7.3）

## 1. 审计范围与方法

- 范围：仓库根目录门面文件、`docs/` 全部 Markdown（原 140 个跟踪文档 + 工作区未入库文档）、`frontend/`、`backend/`、`configs/`、`infra/`、`ops/` 的目录和文件命名。
- 方法：目录清点、Git 跟踪清单、Markdown 相对链接解析、文头状态标记统计、已跟踪文件密钥模式扫描、README 与代码计数交叉核对（router / service / ORM / Alembic / 测试文件数）。
- 约束：工作区存在其他并行任务改动（`frontend/src/interview-lite/`、桌面安装包、`docs/retrieval-tuning.md`、`docs/docs-refresh-2026-12-17.md` 等），本次不提交、不覆盖、不移动它们。

## 2. 主要发现与处理

| # | 发现 | 影响 | 处理 |
|---|---|---|---|
| 1 | `docs/` 根目录平铺 80 篇 Markdown/HTML，现行规范、版本记录、历史报告混在一起 | 新人找不到入口，旧文档易被当成现行操作手册 | 将 76 篇迁入 `guides/`、`architecture/`、`operations/`、`interview/`、`quality/`、`releases/`、`archive/`；自动重写全仓库相对链接和 `docs/...` 路径引用；重写 `docs/README.md` 文档门户 |
| 2 | `docs/architecture/project-structure.md` 仍在描述 6.0 旧根目录和未执行提案 | 结构文档与真实仓库脱节 | 重写为 2026-12-17 当前结构规约（顶层、三层模块、依赖方向、services 逻辑分组、新文件判定表、剩余治理项）；旧稿归档为 `docs/archive/2026-11-16-project-structure-proposal.md` |
| 3 | README / README_EN / backend README / docs 索引版本与计数过期（7.6.1、428 题、61/463、35 测试文件、76 services、40 ORM、14 Alembic 等） | 对外说明与代码事实不一致 | 统一更新为当前实测：7.7.3、572 静态题 + 个人新题区、39 后端测试文件、78 services、41 ORM、15 Alembic revision（head `a7c8d9e0f1a2`）、前端 62 文件 / 479 用例；同时保留「后端全量本轮未跑完」的如实口径 |
| 4 | README 声称 MIT，但仓库没有 `LICENSE` 文件 | 许可声明不完整，商业交付缺法律文本 | 新增根目录 `LICENSE`（MIT）并在中英文 README 链接 |
| 5 | 缺少安全与贡献门面文档 | 外部协作者/交付对象不知道密钥边界、测试门槛与发版步骤 | 新增 `SECURITY.md`、`CONTRIBUTING.md` |
| 6 | 子目录缺少入口 README：`frontend/`、`ops/`、`ops/scripts/`、`infra/`、`configs/`、`backend/scripts/` | 目录靠猜，脚本/配置边界不清 | 新增对应 README；`ops/scripts/` 85 个脚本做分类目录与清理规则，不移动文件避免破坏相对路径 |
| 7 | `backend/pip-nvidia-cuda.pid` 被 Git 跟踪；`.gitignore` 缺 `*.pid`、`.pytest_cache/`、`frontend/dist-*/` | 本机运行残留进入版本库，构建产物可能被误提交 | 从索引移除 PID 文件（本地文件保留）；补齐忽略规则 |
| 8 | 19 篇跟踪文档缺少统一文头状态标记（另有 2 篇为未入库 WIP 不强行改） | 无法快速判断能否照做 | 为 17 篇跟踪文档补 `> 状态：…`，明确现行/部分现行/方案评审稿/历史参考/历史留档 |
| 9 | 已跟踪文件中存在大体积演示音频（`cafe.ogg` 19MB、`wind.ogg` 9.4MB 等）与展示资产 | 克隆体积偏大，不利于持续交付 | 本次记录为后续项，不移动以免破坏前端静态路径；后续可迁对象存储或构建时下载 |
| 10 | 已跟踪文本文件密钥模式扫描（`sk-*` / `pk-*` / `ghp_*` / 私钥头） | 泄密风险 | 0 命中；`infra/*/.env` 均未入库，只跟踪 `.env.example`；真实 `.env` 与本地配置均在忽略规则中 |

## 3. 调整后的仓库交付形态

```text
根目录：README.md / README_EN.md / CHANGELOG.md / LICENSE / SECURITY.md / CONTRIBUTING.md / .env.example
docs/
  README.md                 统一门户与全局口径
  guides/                   上手、测试、迁移、日志、配置、版本
  architecture/             当前架构、模型退避、检索、记忆、工具治理、目录规约
  operations/               部署、Docker、云主机、Langfuse、安全审计
  interview/                面试计划、题库、安排复盘、面试材料与展示页
  quality/                  性能、缺陷台账、实测记录、教训、本交付审计
  releases/                 发布与阶段记录
  archive/                  历史报告、旧提案、旧校对记录
  adr/ pr/ reports/ eval/ demo/ assets/
frontend/README.md
backend/README.md + backend/scripts/README.md
configs/README.md
infra/README.md
ops/README.md + ops/scripts/README.md
```

文档门户的根目录只保留 4 个文件：`README.md`、`project-story.html`，以及因为当前工作区有未提交改动暂留的 `retrieval-tuning.md`、`docs-refresh-2026-12-17.md`；未入库的 `2026-12-16-interview-lite-portfolio.md` 由对应功能分支自行处理。

## 4. 代码目录仍保留的技术债（有触发条件再动）

| 项 | 现状 | 暂不动的理由与触发条件 |
|---|---|---|
| `backend/app/services/` 78 个模块平铺 | 已按 7 个域在 `docs/architecture/project-structure.md` 中逻辑分组 | 全部为平铺 import，脚本与测试也按此导入；出现第二位长期维护者或需要独立部署/测试边界时再按域拆包并保留旧路径 re-export |
| `backend/app/models.py` 41 个模型单文件（约 52KB） | 领域注释清晰，运行稳定 | 拆分需同步 Alembic env/base、模型 import 与迁移链，风险高收益低；等下一次大表功能窗口再做 |
| 前端超大组件（`InterviewPlanTab.tsx` 约 129KB 等） | 已有 62 个测试文件覆盖关键链路，页面已做 `React.lazy` chunk 拆分 | 继续按子面板/纯函数拆，但必须在功能稳定窗口做并跑全量前端测试 |
| `ops/scripts/` 85 个脚本平铺 | README 已分类并写明一次性/核心脚本边界 | 老截图与 smoke 脚本可能仍被本机验收引用；确认 60 天无引用后单独提交移入 `ops/scripts/archive/` |
| 大体积音频/演示资产在 Git 内 | 总体积可接受，当前未阻塞部署 | 当仓库体积影响克隆或需要多渠道分发时，迁到对象存储并保留远程 URL/构建脚本 |

## 5. 本次验证

- Markdown 相对链接全量校验：0 断链（排除引用编号类伪链接）。
- 文档搬迁后跨仓库路径替换：`docs/<old>` 在 README、文档、compose 注释、面试 HTML 中的引用全部改到新路径；对工作区原有改动仅做路径更新，未并入本次提交。
- 本次不修改前后端运行代码、数据库结构或产品版本号，因此未重建镜像；运行中服务仍为 v7.7.3。

## 6. 后续文档维护规则

1. 新文档按 `docs/README.md` 的目录放，不落 `docs/` 根目录；文头必须写状态与校对日期。
2. 新脚本/新配置/新模块先更新对应子目录 README 或 `project-structure.md` 判定表。
3. 数字必须可复算：README、docs 索引、backend README、testing-workflow 四处口径保持一致，改代码计数时一起改。
4. 纯文档/结构整理不必强升版本；涉及运行代码或版本常量时按 `docs/guides/versioning.md` 升级并跑版本防漂移测试。