# Ops（启停、备份、诊断与按需验收脚本）

> 状态：现行（最后校对 2026-12-17）

本目录放**宿主机侧**操作工具，不参与容器镜像构建。脚本按用途分两类：产品运行依赖的入口留在 `ops/` 顶层或 `ops/scripts/`；一次性验收/截图脚本按需使用，不进入发布包。

## 顶层入口

| 文件 | 用途 |
|---|---|
| `start.sh` / `start.bat` | 交互式启停菜单：全套（含 worker）、仅页面、停止（保留数据卷）、状态探针 |
| `stop.py` | 停止 Compose 服务（保留卷） |
| `cpu-wav-console.bat` / `.ps1` | 本机 CPU WAV 预处理控制台 |
| `p2-transcribe.bat` | 本机转写控制快捷入口 |
| `mobile-audit.cjs` | 移动端布局审计脚本（按需） |

## ops/scripts/ 核心运维（文档直接引用）

| 脚本 | 用途 | 破坏性 |
|---|---|---|
| `diagnose.sh` | 八段只读诊断：容器、探针、PG 锁、队列、后端/nginx/worker/应用日志 | 否 |
| `logq.sh` / `logq.mjs` | 按 `request_id` 或错误级别查询 JSONL 日志 | 否 |
| `preflight.sh` | 部署前只读探针检查 | 否 |
| `backup.sh` | PostgreSQL 备份到 `backups/`，支持 `KEEP_DAYS` | 只读数据库、写备份文件 |
| `restore.sh` | 从 dump 恢复数据库，需显式 `--yes` | **是** |
| `full-check.sh` | 完整验证脚本汇总入口 | 视子命令 |
| `start-p2.ps1` / `transcribe-workers.ps1` | Windows 启动与转写 worker 数量切换 | 启停容器 |
| `fetch-whisper-model.sh` | 下载 Whisper 模型 | 写模型目录 |

其余 70 余个脚本为一次性/按需工具（检索数据回填、题库生成、UI smoke、截图、a11y 检查、桌面端联调等），分类清单见 [scripts/README.md](scripts/README.md)。新增脚本请在该 README 登记；确认无人引用的老脚本再统一移入归档目录，不在功能改动里顺手搬。

使用约定：

- 所有脚本从仓库根目录执行，如 `bash ops/scripts/diagnose.sh`。
- 数据库/容器名以 compose 生成的 `p2-siteyeb-*-1` 为准，可用环境变量覆盖（见 [docs/operations/docker.md](../docs/operations/docker.md)）。
- 部署与恢复流程见 [docs/operations/deploy.md](../docs/operations/deploy.md)。