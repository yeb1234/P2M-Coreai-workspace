# P2 · 测试与评估记录

> 状态：部分现行（2026-12-13 实测快照；2026-12-16 新基线见文末增补，旧快照保留不重写；2026-12-17 模型选型/限流测试见 §8.4，12-17 晚视频链接修复与题库/面试线文档口径见 §8.5）
>
> 记录日期：2026-12-13｜HEAD `1d313d7`｜双 LLM 验收见 `docs/architecture/2026-12-13-dual-llm-runtime.md`

## 1. 本次实际运行

| # | 命令 | 环境 | 结果 | 备注 |
|---|---|---|---|---|
| T-01 | `cd frontend; npm test -- --run` | Windows 11 / Node v22 / Vitest 4 | **55 个文件 / 428 个用例全通过**，26.83s | 含组件、store、契约与页面上下文测试 |
| T-02 | `backend/.venv311/Scripts/python.exe -m pytest tests -q` | 本机 Python 3.11 venv | **134 passed，1 deselected**，11.76s | 排除 `test_lite_profile.py::test_lite_health_uses_lite_boundary`：测试环境连 `127.0.0.1:5432` 无监听会挂住，不是代码失败 |
| T-03 | `npx playwright test tests/e2e/real-backend-smoke.spec.ts` | 真实后端 | **1 passed**，4.8s | 真实 HTTP 冒烟 |
| T-04 | `/health` | Media / Lite | 均 **200** | 容器内两套 profile 正常 |

**未运行 / 不能吹的**：

- 没有 10 路 Agent 并发压测；只有 4 路历史内存数据。
- 没有 API 级鉴权/越权集成测试；后端仍以 service 级单测为主。
- 7.2 / pgvector 的检索质量没有复测；第 3 节是历史证据，必须带版本。
- 没有 token 成本聚合看板；`AgentRun` 有原始 token，但没有按天/按用户报表。

## 2. 测试资产盘点

| 层 | 位置 | 数量 | 形态 | 覆盖缺口 |
|---|---|---|---|---|
| 前端单元/组件 | `frontend/src/__tests__/` | 55 个文件 / 428 用例 | Vitest + jsdom | 以 store / 工具函数 / 关键页面为主 |
| 前端契约 | `frontend/tests/contracts/` | 1 个文件 | Vitest | 仅 1 组契约 |
| 前端 E2E | `frontend/tests/e2e/` | 1 条规格 / 3 个浏览器项目 | Playwright | 关键路径覆盖不全 |
| 后端 | `backend/tests/` | 134 passed / 1 deselected | pytest，service 直连 | **没有 API 级集成测试**（无 TestClient 打端点） |
| 在线校验 | `backend/scripts/verify_fixes.py`、`verify_langfuse_trace.py` | 2 个脚本 | urllib / SDK 打真实服务 | 非 pytest，需起容器 / Langfuse |

## 3. 检索质量证据（历史，必须带版本）

### 3.1 27 条固定集（2.94 / SQLite 时代）

来源：`docs/eval/p2_retrieval_cases.json`、`docs/eval/p2_retrieval_eval.py`、`docs/eval/P2-2.94-summary.json`。

| 指标 | lexical | + rerank |
|---|---|---|
| hit@6 | 18/27（66.7%） | 18/27（66.7%） |
| MRR | 0.3963 | 0.3963 |
| P50 | 1753.0 ms | 1699.8 ms |
| P95 | 5772.7 ms | 5727.4 ms |
| 空引用 | 0 | 0 |

**关键限定**：该轮 `vector_coverage_pct = 0.0`，库里没有 embedding，实际比的是词法 + 标题通道 + 重排；不能当作 7.2 pgvector 的成绩。

迭代过程（同一批 27 条）：

| 轮次 | 改动 | hit | MRR |
|---|---|---|---|
| 1 | 无标题通道 | 4/27 | 0.075 |
| 2 | 加标题通道 | 15/27 | 0.336 |
| 3 | 中文分词 + IDF 标题排序 + LIKE 兜底 + 相邻字幕上下文 | 18/27 | 0.396 |

### 3.2 8 条人工集（块检索切换）

来源：`docs/retrieval-tuning.md:176-191`。

| 阶段 | 命中 | 说明 |
|---|---|---|
| 碎片检索（单条字幕，平均 9 字） | 2/8（25%） | 关键词在，上下文不在 |
| 语义块检索（约 565 字/块） | 8/8（100%） | 当时 8,770 个有字幕视频的库 |

同报告记录：重排从 LLM listwise（约 5000 ms）换成 cross-encoder（484 ms），且分数可作阈值。

### 3.3 单次检索各段延迟（历史快照）

`lexical 366ms / embed 24ms / vector 9ms / rerank 484ms`（`docs/quality/retrieval-iteration-report.md:23-30`）。这是 demo 库规模下的数字，不是 98k 块的全量延迟。

## 4. 双 LLM 功能与性能矩阵

同一套请求，分别在 `external_only` 和 `local_only` 下跑；时间是 HTTP 端到端，包含通道重试 / 429 等待。

| 功能 | 外部 DeepSeek | 本地 Qwen4 | 结论 |
|---|---|---|---|
| 主站简单对话 | 200，0.7–12.4s（正常 0.7–1.4s，429 时 12s+） | 200，2.53s | 都可用；外部正常时更快 |
| 主站面试题讲解 | 200，1.43s | 200，40.37s | 外部明显快，本地可用但慢 |
| 笔记 AI 总结 | 200，1.04s（无 429）；20.98s（连续 429 后第 3 次成功） | 200，12.96s | 外部正常时约 1s；429 会拖到 20s |
| 面试答案评估 | 200，13.8–19.9s，score=62 | **45.12s 超时，502** | 外部可用；本地不可用于该功能 |
| 混合检索 | 200，0.77–1.63s，3 条 | 200，0.55s，3 条 | 本地快，但本地策略跳过外部 rerank，排序质量弱 |
| Lite 简单对话 | 200，0.61s | 200，0.78s | 都可用 |

兜底实测：

| 场景 | 结果 |
|---|---|
| `external_first` + 外部坏地址，同步 | 200，16.5s，本地回答“兜底可用。” |
| `external_first` + 外部坏地址，SSE | 200，16.455s，`provider=local`、`degraded_from=external` |
| `local_first` + 本地坏地址，SSE | 200，1.068s，`provider=external`、`degraded_from=local` |

**结论**：

- 外部正常时适合面试题讲解、评估、笔记总结；429 是最大延迟波动源。
- 本地适合断网兜底和轻量问答；面试评估这类长结构化输出 45 秒超时，不能硬扛。
- 兜底是“可用性兜底”，不是“等价替换”：本地策略会跳过外部 rerank，排序质量下降。

## 5. 阈值与参数位置

| 参数 | 值 | 位置 |
|---|---|---|
| RRF K | 60 | `configs/retrieval.yaml` |
| 融合权重 | lexical 0.8 / vector 1.2 / meta 1.5 | `configs/retrieval.yaml` |
| candidate_k | 30 | `configs/retrieval.yaml` |
| rerank_top_n | 20 | `configs/retrieval.yaml` |
| min_vector_score | 0.15 | `configs/retrieval.yaml` |
| 查询向量缓存 | 900 s（代码 LRU 上限 256） | `configs/retrieval.yaml` + `services/hybrid_search.py` |
| RERANK_MIN_SCORE | `.env.example` 0.02；历史评估生效 0.10 | `.env.example` |
| 词法相似度阈值 | 块检索 0.04 起，动态下调 | `services/lexical.py` |
| 本地通道超时/尝试 | 180s / 2 次 | `assistant_runtime_settings` |
| 外部通道超时/尝试 | 120s / 3 次 | `assistant_runtime_settings` |
| 面试评估本地超时 | 45s / 1 次 | `interview_ai._invoke()` |
| 面试评估外部超时 | 75s | `interview_ai._invoke()` |

## 6. 每日五项现状

| 指标 | 现状 | 数据源 | 缺口 |
|---|---|---|---|
| 任务成功率 | **—** | 无按任务类型聚合 | `agent_runs.status` 有原始值，没做成功率视图 |
| 工具调用失败率 | **—** | `tool_metrics` 有熔断/重试计数 | 未按天聚合 |
| 平均执行步数 | **—** | `agent_runs.steps` 可算 | 未出报表 |
| P95 延迟 | **—**（仅检索有历史 P95） | 检索评估脚本 | 对话链路无 P95 |
| 单次 token / 成本 | **—**（tokens 有，成本无） | `agent_runs.tokens_in/out`、`cache_hit_tokens`、`cache_miss_tokens` | 无单价配置与聚合 |

观测补充：

- Langfuse v4 已接入，能看到 `assistant.chat` → `retrieval.hybrid` / `ChatOpenAI` / 工具 observation；fail-open，观测后端挂了不影响业务。
- worker 用 `job_scope(job_id=...)`，`AiJob.id` 同时作为无 HTTP 上下文时的 `request_id`。
- 目前没有把 trace 数据聚合成每日看板；结论仍然是“有原料、缺报表”。

## 7. 回归与合并

- 本轮只更新 `docs/interview/` 与 `frontend/src/data/interview/projectProfiles.ts` 的面试材料，未修改业务逻辑。
- 双 LLM 功能已在 `cba5959` 合并到 `main`；本轮文档基线为 `1d313d7`。
- Git 工作树在切分支前就存在大量未提交改动；本轮没有把这些改动混进面试材料提交。
- 外部 Key 只在 `.env` 与数据库；`.env` 被 `.gitignore` 忽略，不能提交。

## 8. 2026-12-16 增补（新基线，面试引用优先用本节；第 1–7 节为 12-13 历史证据）

- **回归数字**：后端 **184 passed，2 skipped**（31 个 `test_*.py`，隔离测试库 `p2learning_test` + Redis DB 1）；前端 **60 个文件 / 454 个用例**（`src/__tests__` 59 + `tests/contracts` 1）；新增 `interviewPlanQueue.test.tsx` 5 例与 `interviewScheduleTab.test.tsx` 3 例（安排列表与周历联动、读取最近 JD 创建、复盘后预填下一轮）。`npm run build` 通过。E2E 目录 4 个 spec 本轮未重跑。
- **API 级用例不再是空白**：`backend/tests/test_interview_plan_jobs.py` 用 FastAPI 路由直接断言 202 入队、`latest`、同用户同类型去重、额度不足、跨用户 404、非法参数 422；`test_interview_schedules.py` 覆盖安排 CRUD、`schedule_items` 联动复用、复盘 upsert 与跨用户 404/非法参数 422；但整体仍以 service 直连为主，不能吹成全量端点鉴权测试。
- **真实链路实测（本地通道）**：20 分钟 3 题队列任务 66s 完成；120 分钟约 20 题 296s 完成、输出 19 题、`attempts=1`，刷新后浏览器自动恢复任务并渲染结果；此前同配置报 `local: Request timed out`。
- **超时参数（12-16 中间值，已被 12-17 口径覆盖）**：本地单次下限 300s、`local_timeout_s` 默认 600s（可调 30–1800）；面试计划本地 900s / 预算 930s，JD 600s / 630s；队列作业在 v7.4.0 收敛为 20 分钟、最多 2 次（每次重试是新 RQ job）；`max_tokens` 按题量算（20 题 10200，上限 12000）。旧第 5 节的 180s/45s 为 12-13 时点值。
- **队列化**：面试计划/JD 从同步 HTTP 改为 `interview_plan_jobs` + RQ `interview_plan` 队列 + 独立 `interview-worker`，按 `user_id + kind` 隔离，刷新恢复；细节见 `docs/interview/2026-12-16-interview-plan-ai.md` 第十、十一节与 `docs/guides/background-tasks.md`。
- **仍不能吹的**：本轮真实链路是内置浏览器手工验收，不是自动化 E2E；面试安排/复盘已重建容器并应用迁移，但尚未做登录态浏览器端到端验收；`local_timeout` 放宽属测试期策略，生产需收紧；没有 token 成本报表、没有全量端点鉴权测试、12 路以上并发未压测。

### 8.1 2026-12-16 v7.6.0 增补（面试助手读屏与知识库）

- **现行回归数字**：后端 **191 passed，2 skipped**（33 个 `test_*.py`）；前端 **60 个文件 / 459 个用例**；`npm run build` 通过；无新增数据库迁移（Alembic head 仍 `e5f6a7b8c9d0`）。
- **新增用例**：`backend/tests/test_interview_assistant_context.py` 3 例（面试页有效意图与 12000 字上下文保留、项目状态/题库真实状态注入、个人档案按 user_id 隔离）；前端 `assistantPageContext.test.ts`、`chatIntent.test.ts`、`interviewPlanQueue.test.tsx` 补充生成计划题号上下文与「第N题」意图断言。
- **真实链路实测（Playwright + 本地模型）**：AI 计划页载入 5 题归档计划后问「第二题咋回事」，请求 `intent=interview-question`、`page_context` 含 `[当前生成计划题目清单` 与第 2 题，回答命中当前计划第 2 题（项目追问，原题库 X-MINE-09）；面试页问 P12 项目现状，助手调用 1 次 `get_project_status` 并回答真实证据与“不能吹的边界”。截图 `.ui-audit/v760-assistant-q2.png`。
- **仍不能吹的**：生成结果上下文由前端快照提供，页面未打开或已清空计划时助手不会再凭空看到该计划；项目档案是静态 JSON 同步副本（前端 `projectProfiles.json` 为唯一真源），不是实时扫描代码仓库；没有 token 成本报表与全量端点鉴权测试。

### 8.2 2026-12-16 v7.6.1 增补（桌面端刷新与断网白屏）

- **现行回归数字**：前端 **61 个文件 / 463 个用例**（新增 `appErrorBoundary.test.tsx` 4 例）；后端不变 **191 passed，2 skipped**；`npm run build` 通过；前端版本 `7.6.1`，桌面壳 `1.0.1`。
- **桌面端实际验收（Electron/Playwright，开发壳 + win-unpacked 打包 exe）**：在线 F5 刷新正常；断网 F5 / 应用菜单「重新加载」（Ctrl+R 等价）进入本地 `offline.html`（显示目标地址、错误码、配置文件路径、每 3 秒自动检测说明）；服务恢复后自动重连业务页；离线页「立即重新连接」按钮可立即恢复；启动时服务未启动显示离线页、服务启动后自动重连。打包后 `P2M Desktop.exe` 同样通过。
- **前端兜底实测**：`AppErrorBoundary` 单测覆盖正常渲染与抛错后显示「页面加载失败 + 重新加载」；`claimPreloadAutoReload` 覆盖 15 秒冷却内只自动刷新一次、storage 不可用时交给错误边界。
- **仍不能吹的**：离线页只负责重连，不缓存业务页面内容（断网时不能继续浏览已加载过的页面）；桌面端自动重连依赖每 3 秒探测目标根路径返回 2xx/3xx，若 nginx 返回 5xx 会继续停留在离线页；没有对真实掉网（拔网线/关 Wi-Fi）与代理超时做长期稳定性压测。

### 8.3 2026-12-16 `d5de91f` 增补（出题缓存、版本与事件日志）

- **现行测试口径**：后端 **34 个 `test_*.py`**（新增 `test_interview_generation_cache.py` 9 例）；本轮定向回归 **85 项通过**（`test_interview_plan_jobs.py` / `test_interview_library.py` / `test_api_cache.py` 33 + 档案 / 安排 / 计划 / 助手上下文 / 管理健康 / ops / LLM 缓存 / 检索缓存 / 记忆缓存 43 + 新文件 9）。全量基线仍为 191 passed / 2 skipped（33 文件），本轮全量套件约 35% 手动终止，未重跑。前端 `npm run build` 通过，面试相关 Vitest 22 项通过。
- **新增用例覆盖**：`cache_store` 读写 / TTL 过期 / 统计 / 超 2MB 不缓存；出题指纹空白规范化、风格顺序无关、用户隔离、提示词 / 模型路由变化失效；提交命中缓存不扣额度、不入队、自动归档、日志 `cache_hit, done`；worker 命中缓存退额度且不调用生成；版本与 `frontend/package.json` 防漂移；事件日志敏感键脱敏与落库；管理端 `/api/admin/versions`、`/api/admin/event-logs`；运行时设置快照读取。
- **线上与迁移**：生产库 `alembic_version=f6a7b8c9d0e1`，`system_event_logs` 与 `interview_plan_jobs` 新列存在，`ix_*` 索引 114 → 98；`backend / worker / interview-worker` 新镜像部署，`/health` 返回 `version=7.6.1`。
- **仍不能吹的**：本轮未对缓存命中率做生产流量统计（只有单元 / 路由断言与 `object_cache` 计数器）；全量后端测试未重跑；缓存命中测试基于 SQLite 与假 Redis；模型路由变化依赖设置页保存后重新构建指纹，手动改库或绕过保存接口需清缓存。

### 8.4 2026-12-17 增补（模型快捷选型、退避策略与检索限流）

- **测试口径**：后端测试文件 **35 个**（含 `test_upstream_rate_limit.py` 14 例，覆盖 RPM/TPM 滑动窗口等待、429 原因分类、`Retry-After` header/body 解析、±20% jitter 边界、共享冷却、embedding/rerank 4xx 不重试与 5xx/网络重试耗尽）。2026-12-17 晚 RX 7800 XT 全量实测：后端 **228 passed / 2 skipped**（19.72s），前端 **61 文件 / 469 用例通过**（29.61s），`npm run build` 通过；详见 `docs/quality/2026-12-17-local-llm-full-test-7800xt.md`。历史 12-16 基线为后端 191 passed / 2 skipped、前端 463 用例。
- **检索链路真实校验**：后端镜像重建重启后真实检索返回 `cross_encoder`、无降级；SiliconFlow `BAAI/bge-m3` 1024 维 + `BAAI/bge-reranker-v2-m3` 已生效。
- **模型选型验收（Playwright 路由拦截 Mock，不产生真实外部费用）**：聊天助手可切本地/外部与具体模型，外部默认 `deepseek-v4.1-flash-1017`，改选 `qwen3.8-27b` 请求体正确；面试计划三枚推荐 chips 可见，快捷外部出题提交 `llm_provider=external`、`llm_model=deepseek-v4.1-flash-1017`；设置页外部常用模型 chips 可见；桌面与 390px 无横向溢出、无 pageerror。截图 `.ui-audit/chat-model-picker.png`、`.ui-audit/settings-external-chips.png`、`.ui-audit/plan-model-presets.png`。
- **参数现况（2026-12-17 晚生产库）**：本地 600s / 2 次，外部 120s / 3 次，退避基数 1.0s、上限 8.0s，`llm_usage_policy=local_first`（本地优先、外部兜底）；面试计划 / JD 与模拟面试评估本地 `max_attempts=1`（计划 900s/930s、JD 600s/630s、评估预算 330s）。真实本地/真实外部双向兜底均已验证；`local_only` 版本 `df6b8b05` 保留。
- **仍不能吹的**：14 项限流测试是单测/假客户端，不是硅基流动真实 429 压测；没有做并发压测证明 300 RPM / 150k TPM 下的持续吞吐；模型选型 UI 验收为路由 Mock；全量单测多数仍 monkeypatch 上游，真实模型链路由独立探活与双向兜底实测覆盖。

### 8.5 2026-12-17 晚增补（视频链接修复、题库与面试线文档）

- **视频推荐链接修复回归**：新增后端 `tests/test_video_mentions.py` 5 例（标题简写/空格全半角/多写法保留/未命中不误连/检索 trace 优先），新增前端 `chatVideoLinks.test.ts` 3 例（只替换文本节点、不碰 `code/pre/a`）；后端相关测试 14 条通过；前端全量 **62 文件 / 476 用例通过**，`npm run build` 通过；真实容器截图验证三条推荐标题均成链接（`video_id` 46366 / 46635 / 49772）。
- **测试口径更新**：后端测试文件现为 36 个；本轮未重跑后端全量，最新完整后端基线仍为 12-17 晚 228 passed / 2 skipped（未含本次新增的 5 例）。面试时把“全量基线”和“本次定向回归”分开说。
- **题库与出题 Agent 证据**：题库建表方案是讨论稿（`docs/interview/2026-12-17-question-bank-new-area-discussion.md`，未建表、未迁移），出题计划/JD 任务与缓存已有实现与单测；架构与真实面试规划图见 `docs/interview/index.html#interview-arch` 的 02B / 02C。`index.html` 本轮用 Playwright 检查：桌面端两张大图渲染正常、无 console error；390px 移动端两张图在 `.arch-wrap` 内可横向滚动（`scrollW≈1132` / `clientW=352`），整页无横向溢出（`docScrollW=390`）。新增卡片内行内代码已允许任意位置换行，修复了长字段名从卡片溢出的问题。