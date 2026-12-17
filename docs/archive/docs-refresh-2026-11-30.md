# 2026-11-30 全仓文档校对记录

> 状态：现行（本次校对清单，2026-11-30）

## 一、范围与方法

- 基线：`main` @ `8faa401`；仓库 902 个已跟踪文件，其中 84 个 Markdown。
- 检查项：Markdown 相对链接、HTML 本地 `href/src`、端口与计数对代码/配置回查、`docker compose config` 语法校验。
- 原则：历史文档不删正文，只补状态行与「后续变化」注记；端口与计数以代码、compose、`.env.example` 为准。

## 二、修改清单

| 文件 | 发现的问题 | 处理 | 依据 |
|---|---|---|---|
| `docs/README.md` | 3 条断链指向根目录不存在的 BUGFIXES / PERFORMANCE / ai-job-center；把 `README_cn.md` 写成「与 README 对应的中文版」；监控写「未分配」；缺 interview、tool-governance、eval/reports 等条目 | 链接改到 `docs/` 实际文件；补 `README_EN.md` 行并把 `README_cn.md` 标为历史留档；监控改 `12702`；补面试材料、评估与专项报告、工具治理、端口规划页、2.93 报告、两份 11-19 记录 | 实际文件清单；`docs/README.md`「写文档的三条约定」 |
| `README.md` | 「13 个受治理工具」；顶部「架构说明」指向 3.0 历史快照；内文同样只链 3.0 快照；监控口未注明独立进程 | 改为 18；导航改「架构与拆分」指向 7.2 拆分文档；内文改链 7.2 拆分 + 检索设计 + 部署；监控口注明独立进程 | `tool_registry.py:46-226`；`docs/releases/2026-11-20-p2-7.2-media-split.md` |
| `README_EN.md` | `Thirteen governed tools`；Architecture 指向 3.0 快照；同上的监控口 | 改为 `Eighteen`；导航与内文链接同步中文版；监控口注明 standalone process | 同上 |
| `README_cn.md` | 标「现行」，与 README.md 双入口冲突；6.0 的 13 工具未标时点 | 改为「历史留档（长版，内容基线 2026-11-20）」，注明 6.0 数字按当时记录、7.2 已增至 18 | 文件内容与发布日期；`README.md` 底部历史说明 |
| `docs/architecture/tool-skills-governance.md` | 「当前注册的 13 个工具」，表只有 13 行；缺 `interview-coach` 与 Lite 能力包说明 | 补 5 个缺失 `ToolSpec`（含 `ask_user`）、18 行全表；补 `interview-coach` 与 7 个 `lite-*` 能力包，写明 Lite MCP 11 / capabilities 10 | `tool_registry.py:46-226`；`skills.py:166-232`；`mcp/registry.py:360-384` |
| `infra/docker-compose.yml` | 注释写「API：12402 = 124 段 + 02」，映射默认值却是 `${API_PORT:-12702}`；监控注释与 README 不一致 | 默认值改 `${API_PORT:-12402}`；监控注释改为「只读看板独立进程，不在 compose；当前未常驻」 | `docs/guides/2026-11-16-端口号段规划.html`；`.env`；`.env.example:106` |
| `.env.example` | `MONITOR_PORT` 无说明，容易被当成 compose 变量 | 补一行注释：`monitor_server.py` 内写死 12702、compose 不读取 | `artifacts/pipeline-monitor/monitor_server.py:35` |
| `CHANGELOG.md` | 7.0（2026-11-21）夹在 11-20 条目之后，不符合「按时间倒序」 | 整段移到 11-20 Lite 之前；校对日期改 2026-11-30 | 文件头维护约定 |
| `docs/guides/run.md` / `docs/operations/docker.md` / `docs/operations/deploy.md` / `docs/operations/deploy-tencent.md` | 监控写「未分配」；`.env.example` 与 `docker-compose.yml` 行号引用漂移（95/96/97/100/164/201/407/408） | 监控改 12702；行号改为 105/106/107/115/167/204/500/501；`run.md` 的 `README_cn.md:72` 假引用改为「旧版写法、未实跑」 | 逐行回查 `.env.example` 与 compose |
| `docs/operations/security-audit.md` | 端口附录仍写「监控段未分配」 | 改 12702；CORS 引用行号 74→84 | 同上 |
| `docs/archive/2026-11-15-3.0-architecture.md` | 「现行部署拓扑」注里写「监控段未分配」 | 改 12702 独立只读看板 | 同上 |
| `docs/architecture/project-structure.md` | 自设的「services > 60 个就重启再分层」信号已越线，文档未记 | 加「后续变化（2026-11-30）：61 个 service，暂不启动再分层」 | `backend/app/services/` 实测 61 |
| `docs/releases/2026-11-20-7.1-workbench.md` | 无状态行；「不合并 main」与现状冲突 | 补状态行；边界下加「已随 7.2 并入 main」注记 | `docs/README.md` 基线行 |
| `docs/archive/2026-05-16-2.93-technical-report.md` / `docs/archive/2026-11-19-bugfix-log.md` | 无状态行 | 分别补「历史参考」「历史留档」 | 文头规范 |
| `docs/demo/evaluation.md` | 标「现行（本轮实测）」，实际是 2026-11-16 快照，且含失效 worktree 路径 | 改「历史留档」；补测试基线变化与现行测试文档入口 | `docs/guides/testing-workflow.md` |
| `docs/interview/01`～`05` | 无 `> 状态：` 行 | 各补「现行（2026-11-30，HEAD 8faa401）」 | 文头规范 |

## 三、未改动与待决定

- **端口保持 12402**：端口规划页、`.env`、`.env.example`、三份 README、`backend/README.md`、compose 注释全部一致，只有 compose 默认值是 12702，已按多数口径修正；未做 124→127 迁移，未改本地 `.env`。
- **历史正文保留**：3.0 架构快照、`docs-refresh-2026-11-16.md`、2.x 报告只加状态或注记，不改当时的叙述与数字。
- **未触碰**：`infra/lite-demo/seed_demo.py`、`infra/nginx.conf` 是本次任务之前就存在的未提交改动，保持原样；未提交、未推送。
- `docs/reports/` 下 8 份专项报告未逐份补状态行，按文件夹级「历史参考」登记。

## 四、复核方式

```powershell
# Markdown 相对链接
$files = git ls-files '*.md'
foreach ($f in $files) { ... ](...) ... Test-Path ... }

# compose 语法
docker compose --env-file .env -f infra/docker-compose.yml config --quiet

# 计数
(Get-ChildItem backend/app/services -Filter *.py | ? Name -ne __init__.py).Count   # 61
(Select-String backend/app/agents/tool_registry.py -Pattern '^\s+name="').Count   # 18
(Select-String backend/app/main.py -Pattern 'include_router').Count               # 19
```

本次结果：Markdown 真实断链 0（仅剩 `data-quality-cleanup.md` 里 `[itjc8.com](1)` 的 1 处误报）；HTML 相对链接 0 断链（扫出的 2 处 `/demo/api/status`、`/favicon.svg` 是运行时 API 与 `public/` 根路径，不是文件链接）；compose `config --quiet` 通过。
