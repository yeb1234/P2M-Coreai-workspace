# P2 面试 Agent：AI 模拟面试计划功能交付报告

> 状态：部分现行（第一至九节为 2026-12-16 早间交付与晚些时候的修复留档；当天下午起已放宽本地超时并改为 RQ 后台队列，最新口径见第十至十五节；v7.3.1 的 1800s/40min 等值已被 v7.4.0 第十三节收敛覆盖；v7.5.0 新增第十四节资料档案；v7.6.0 新增第十五节面试助手读屏与知识库接入；2026-12-17 模型退避与限流策略见第二十节）

- 日期：2026-12-16
- 仓库：`C:\SiteYeb`
- 线上入口：`http://127.0.0.1:12302/#/interview` → 「AI 面试计划」
- 验证模型：本地 Strata / Qwen4（`local` / `qwen4-35b-a3b-compact`，`llm_usage_policy=local_only`）
- 外网参数：保持原配置，未改动原外网模型配置与模型版本；本次本地验证只走 `local_only` 通道

## 一、这次做了什么

| 模块 | 内容 |
|---|---|
| 后端接口 | 新增 `POST /api/interview/plan/jd`（AI 生成 JD）与 `POST /api/interview/plan/generate`（AI 生成模拟面试计划）；带登录鉴权、限流、每日额度 consume/refund、502 可读错误 |
| 联网检索 MCP | 新增 `backend/app/services/web_search_mcp.py`，用原始 httpx Streamable HTTP JSON-RPC 调用阿里云百炼 WebSearch MCP（不引入 `mcp` SDK，避免依赖冲突）；TWO-step 查询、15s 单次超时、600s TTL 缓存、来源透传；MCP registry 新增只读工具 `web_search` |
| 计划生成 | 新增 `backend/app/services/interview_plan.py`：JD 生成 → 联网检索 → 个人题库匹配 → LLM 排题 → 结构化归一化；按面试时长与风格估算题数；禁止选择题；支持 5 种风格（基础概念/场景题/围绕项目/高级进阶/手写题）；未选「手写题」时禁止出现 `handwrite` 题；每题生成 `referenceAnswer`（可直接照读的参考答案，80–180 字）与 `answerOutline` 回答要点，旧计划无参考答案时用回答要点兜底 |
| 个人题库联动 | `interview_library.select_plan_bank_references` 按 JD/简历/岗位/风格打分，默认取 6 题作为参考（题干/标签/答案摘要）；计划结果返回 `bankQuestionId`、`bankReferences`、`bankCitedCount`、`bankTotal`，并校验题目只能引用本次检索到的题库 ID |
| 本地 LLM 适配 | 本地通道走紧凑模式：裁剪 JD/简历/来源/题库上下文、限制单段输出长度、`max_tokens=3400`、`timeout_s=220`；外网通道保持原提示与 5200 token 预算 |
| 前端页面 | 新增 `InterviewPlanTab.tsx` / `.css`：公司/岗位/薪资（默认 10–20K Agent 开发）、AI 生成 JD + 手动 JD、简历编辑/载入默认简历、时长快捷/自定义、5 种风格多选、实时预估题数、分步 loading、错误/成功提示、淡蓝色结果面板、题目卡参考答案区块、个人题库徽标与参考题列表、联网来源列表、方案持久化（`p2.interview.plan.v1`） |
| 导出 | `interviewPlanExport.ts` 支持导出 Markdown、导出 HTML（自包含淡蓝样式、转义、打印样式、危险 URL 过滤）与文件名清理，并同步导出每小题的参考答案；新增应用内「预览 HTML」弹层（iframe），避免 blob 新标签页在部分浏览器变空白 |
| Docker 网络修复 | 修复 Docker Desktop 容器出站仍被旧静态代理 `127.0.0.1:7897` 阻断的问题；详见第三节 |
| 配置透传 | `infra/docker-compose.yml` 两处 env 块透传 `BAILIAN_MCP_*`；`.env` 已配置百炼 MCP Key（不进 Git） |

## 二、核心流程

1. 用户填写公司/岗位/薪资，可点「AI 生成 JD」（先检索百炼 WebSearch MCP，再让 LLM 生成 JD），也可直接粘贴 JD。
2. 填写简历（内置默认简历，可替换）。
3. 选择面试时长（20–180 分钟，快捷 30/45/60/90/120）与风格（多选，至少 1 种）。
4. 系统按风格平均每题耗时估算题数：`basic=4, scenario=7, project=6, advanced=6, handwrite=10`，`round(duration/avg)`  clamp 3..20。
5. 生成计划固定三步：① 联网搜索 MCP 检索岗位资料 → ② 检索本应用个人题库参考题 → ③ LLM 结合 JD、简历、来源与题库排题。
6. 结果展示：岗位画像、候选人画像、面试策略、能力权重、面试节奏、逐题卡（题型/难度/约分钟/我的题库标签/考察点/可能追问/回答要点/为什么问）、简历风险、准备建议、建议反问、个人题库参考、联网来源；支持导出 MD/HTML 与页内预览 HTML。

## 三、Docker 网络问题根因与修复

- 现象：容器内访问外网 HTTPS 全部失败，错误指向 `static system HTTP proxy http://127.0.0.1:7897`；宿主机系统代理注册表已关闭，但 Clash 服务留下的 **WinHTTP 代理** 仍是 `127.0.0.1:7897`，Docker Desktop 启动时读取了 WinHTTP 代理。
- 修复：以管理员权限执行 `netsh winhttp reset proxy`，随后 `docker desktop restart`。
- 结果：容器内 `curl https://www.baidu.com` 返回 `200`；`curl https://dashscope.aliyuncs.com` 返回 `404`（根路径 404，TLS/网络已通，说明已不再被代理阻断）。
- 说明：`docker desktop restart` 会重启本机 Docker 的所有容器；P2 容器已重新构建并恢复运行。

## 四、本地 LLM 真实链路验证

| 项目 | 结果 |
|---|---|
| 登录接口 | `admin / admin` 成功 |
| 容器出站 | `baidu=200`；`dashscope=404`（网络可达） |
| `/api/interview/plan/jd` 真实调用 | `provider=local`、`model=qwen4-35b-a3b-compact`、耗时 `25087ms`、`webSearch.used=true`、来源 `8` 条、JD 长度 `1139` 字、额度 `2/50` |
| `/api/interview/plan/generate` 真实调用 | `provider=local`、`model=qwen4-35b-a3b-compact`、耗时 `71495ms`、`webSearch.used=true`、来源 `8` 条、题数 `9`、时间线合计 `60min`、手写题 `0`、个人题库参考 `6` 题、命中复用 `2` 题（`D-42`、`X-MINE-08`）、无选择题 |
| 计划含参考答案复测（2026-12-16 04:13） | 本地模型耗时 `99388ms`，9 道题全部带 `referenceAnswer`，最短 `133` 字、平均 `159.8` 字；`webSearch.used=true`、来源 `8` 条、个人题库命中复用 `4` 题、手写题 `0` |
| WebSearch 检索词 | 「某 AI 应用公司（深圳） AI Agent 开发工程师 10-20K 招聘 岗位职责 任职要求 技能要求」与「AI Agent 开发工程师 面试 常考 技术栈 能力模型 2026」 |
| 页面实际生成（浏览器） | 结果面板正常渲染：淡蓝计划面板、9 道题、联网 MCP 8 条来源、个人题库参考 6 题/已命中 2 题；页面耗时约 `112.9s`（本地模型在页面并发环境下略慢，前端超时 260s 可覆盖） |

### 页面验收

- 浏览器登录 `http://127.0.0.1:12302` 成功进入「面试 Agent」。
- 「AI 面试计划」Tab 正常展示表单、时长快捷按钮、风格多选、预估题数、三步提示。
- 点击「生成模拟面试计划」后完成三步 loading，成功展示淡蓝结果面板、题目卡、个人题库标签与参考列表、联网来源。
- 点击「预览 HTML」打开应用内预览弹层，iframe 内容渲染成功（标题「AI Agent 开发工程师模拟面试计划（60min / 9题）」，正文约 6194 字符）；「导出 MD / 导出 HTML」按钮可用。
- 页面记录：今日 AI 额度 `5 / 50`；生成结果持久化到本地存储，刷新后可恢复。

## 五、测试与构建

| 检查 | 结果 |
|---|---|
| 后端定向测试 `pytest tests/test_interview_plan.py tests/test_interview_library.py -q` | `23 passed`（含风格/题数、计划归一化、WebSearch 解析、MCP 注册、个人题库校验、本地紧凑 prompt、参考答案归一化测试） |
| 前端定向测试 `npm test -- --run src/__tests__/interviewPlan.test.tsx` | `6 passed`（含参考答案的 MD/HTML 导出断言） |
| 前端全量测试 `npm test -- --run` | `57 files / 437 tests passed` |
| 前端生产构建 `npm run build` | 通过（`dist` 产出成功） |
| 后端容器重建 | `docker compose --env-file ..\.env -f docker-compose.yml up -d --build backend` 通过 |
| 说明 | 后端全量 pytest 在本机 10 分钟窗口内未跑完（历史集成用例存在等待外部依赖的情况）；本次功能相关 23 项测试全部通过，真实链路已验证 |

## 六、变更文件

后端：
- `backend/app/services/web_search_mcp.py`（新增）
- `backend/app/services/interview_plan.py`（新增）
- `backend/app/services/interview_library.py`（新增个人题库计划检索）
- `backend/app/routers/interview.py`（新增计划接口与模型）
- `backend/app/mcp/registry.py`（注册 `web_search`）
- `backend/app/database.py`（`bailian_mcp_*` 配置字段）
- `backend/tests/test_interview_plan.py`（新增）

前端：
- `frontend/src/components/interview/InterviewPlanTab.tsx` / `.css`（新增）
- `frontend/src/components/interview/InterviewPage.tsx`（新增 Tab 与入口）
- `frontend/src/data/interview/planDefaults.ts`（新增）
- `frontend/src/data/interview/types.ts`
- `frontend/src/lib/interviewPlanExport.ts`（新增）
- `frontend/src/lib/interviewApi.ts`
- `frontend/src/__tests__/interviewPlan.test.tsx`（新增）

部署/配置：
- `infra/docker-compose.yml`（透传 `BAILIAN_MCP_*`）
- `.env`（本地环境配置，不提交 Git）

## 七、后续建议

> 后续变化（2026-12-16）：本节三条建议中，「加异步任务/轮询」已在第十一节落地为 RQ + Redis 持久化队列；`timeout_s=220` 已在第十节放宽为本地 900s / 预算 930s；只有「调高题库复用上限」仍保持现状。

- 本地 Qwen4 生成计划约 70–115 秒，属于本地算力限制；若想更快，可继续减少默认简历长度或降低题数上限，当前 `timeout_s=220` 已为本地留足余量。
- 建议后续为「计划生成」加一条异步任务/轮询或 SSE 进度，避免长请求占用浏览器连接。
- 个人题库检索当前最多取 6 条参考，本地紧凑模式取 4 条；如希望更高比例复用题库，可调高 `bank_refs` 上限并观察耗时。

## 八、后续修复（2026-12-16 晚）

用户反馈：填写 20–30K 时 AI 生成 JD 仍写成 10–20K；同时「载入我的简历」应拆成上传简历文件与恢复默认模板。

修复内容：
- `backend/app/services/interview_plan.py`：JD prompt 去掉写死的「10–20K 初级/中级」约束，新增 `_salary_guidance()` 按用户填写薪资动态校准岗位级别，并要求标题与薪资概览严格使用用户薪资；未填薪资时才回落通用口径。
- `backend/app/services/resume_parser.py`（新增）：支持 `.md` / `.markdown` / `.txt` / `.docx` / `.pdf` 上传解析为可编辑文本；大小上限 5MB、文本上限 12000 字、解压体积保护、加密/扫描 PDF 与旧版 `.doc` 可读错误提示。
- `backend/app/routers/interview.py`：新增登录保护的 `POST /api/interview/resume/parse`，不落盘、不耗 AI 额度。
- `frontend/src/components/interview/InterviewPlanTab.tsx` / `.css`：简历区拆为「上传简历文件」与「恢复默认简历模板」；上传后回填文本框并提示解析结果/截断。
- `frontend/src/lib/interviewApi.ts`、`frontend/src/lib/videoApi.ts`：支持 FormData 上传并复用既有鉴权/超时/错误处理。
- `backend/requirements.txt`：加入 `pymupdf==1.26.7` 供 PDF 文字层抽取。
- 测试：`backend/tests/test_interview_plan.py`、`backend/tests/test_resume_parser.py`、`frontend/src/__tests__/interviewPlan.test.tsx`。本次后端 19 项通过，前端全量 57 文件 / 437 项通过，`npm run build` 通过。

提交：`bd4061c`、`652f4e8`、`33e1580`（main）。

### 上线验收（2026-12-16 11:15，Windows 本机浏览器）

- 已部署 main `33e1580`，前端重新构建（`InterviewPlanTab-D8QsJZOM.js`），后端容器重建并处于 healthy；外网/本地 LLM 配置未改动，面试计划仍走本地通道 `qwen4-35b-a3b-compact`。
- 简历上传：页面存在隐藏文件框，`accept=".md,.markdown,.txt,.docx,.pdf"`；上传测试文件 `resume-test.md` 后，简历文本框由 1305 字默认模板回填为 59 字 MD 内容；点击「恢复默认简历模板」后恢复为 1305 字默认模板。接口层另测 MD / DOCX / PDF 三种格式均返回 200。
- 20–30K JD：页面把薪资范围改为 `20-30K` 后点击「AI 生成 JD」，实际返回 200；结果面板显示「联网检索已使用 · 8 条来源」，JD 标题为 `# AI Agent 开发工程师`，薪资行为 `**薪资：20-30K ｜ 地点：深圳 ｜ 经验：3-5年 ｜ 学历：本科及以上**`，全文 1389 字，未再出现 `10–20K`。本次页面请求受本机本地模型并发排队影响耗时 171.6 秒（在前端 240 秒超时内完成）；同一接口空载实测 33.8–35.5 秒。
- 运行态接口复测：`POST /api/interview/resume/parse` 对 MD / DOCX / PDF 均 200；`POST /api/interview/plan/jd` 传 `salary=20-30K` 返回 200、`contains_10_20=false`、`contains_20_30=true`、`webUsed=true`、`sources=8`。
- 自动化回归：后端相关 19 项通过；前端全量 57 文件 / 437 项通过；`npm run build` 通过。

## 九、默认简历按全量项目与 147 看板更新（2026-12-16）

- 扫描来源：147 看板线上 `http://192.168.3.147/projects.json`（`meta.updated = 2026-12-15`，16 个项目：P1/P2/P3/P4/P5/P6/P7/P8/P9/P10/P12/P15/P99/P01/P02/P03）；以线上数据为准，本机 `_portfolio/web/projects.json` 的 2026-12-10 快照已过时。
- `frontend/src/data/interview/planDefaults.ts`：默认简历改为按 2026-12-15 线上 147 口径；P12 扩为 P12 企业 Harness 研发中台，写入 DeepSeek Harness 三类执行器（simulated/headless/SDK）、S1–S8 段位暂停/恢复/续跑、证据关联与事件链回放、多 Agent 交叉评审、硬门禁与人工审批、Token 账与资产版本绑定、对象存储与元数据/索引边界、P12M 六视角原型与 PLM/MES/QMS/ERP 单向同步边界；P2 更新为灵境 CoreAI 学习助手（Web + Windows exe、五种路由、目标驱动排程、FTS5 + 向量双索引）；P5 增加 Neo4j、Ontology/Graph/Wiki 混合检索；同步 P1 SlimTrack、P4 Agent 商城、P7 企业 Harness 资源管理、P10 AI Project Manager、P02 DeepResearch。
- `frontend/src/data/interview/projectProfiles.ts`：项目档案同步到 147 线上口径，补齐 P12、P01，更新 P1/P2/P3/P4/P5/P6/P7/P8/P9/P10/P12M/P02/P03；旧题里的 P1 SimTrack / P7 HarnessAuto / P8 全栈抽卡迁到 `*_LEGACY` 独立档案，避免旧题误用新项目背景。
- `frontend/src/components/interview/InterviewPlanTab.tsx` 的迁移逻辑扩展为同时识别最早简版与 2026-12-16 首次 P12 版两个旧默认模板，旧缓存自动迁移到新模板；用户手动编辑或上传的简历保持原样。
- 验证：前端定向测试与全量测试通过，`npm run build` 通过；内置浏览器刷新并进入「AI 面试计划」后，简历框显示新模板且包含「P12 企业 Harness 研发中台 / DeepSeek Harness / P12M」。
- **2026-12-17 更正（P2 口径）**：上面这条里 P2 的「五种路由、FTS5 + 向量双索引」是 2026-12-16 沿用 147 看板的旧描述，与当前代码不符。已同步更正 `frontend/src/data/interview/projectProfiles.json`（及后端镜像 `backend/app/data/interview_projects.json`）与 `frontend/src/data/interview/planDefaults.ts` 默认简历：P2 技术栈改为 PostgreSQL 17 + pgvector / Redis + RQ / Docker Compose / LangGraph / Faster-Whisper；检索改为「三路召回（pg_trgm 词法 + 视频级路径元数据 + pgvector HNSW 向量）+ 加权 RRF（k=60，0.8/1.2/1.5）+ bge-reranker-v2-m3 cross-encoder 重排」，查询改写为规则式不调 LLM；对话改为 LangGraph ReAct + 受治理工具集 + interrupt 写前确认，不再是五种意图路由。旧默认简历（含上述旧口径）保留为 `V3_DEFAULT_CANDIDATE_RESUME` 迁移哨兵，已保存旧默认值的浏览器会自动迁到新模板；更正记录见 `docs/docs-refresh-2026-12-17.md` 第 7 节。
- 口径说明：以 147 线上 2026-12-15 版本作为项目事实源；P12 标注为本地开发版本、未部署公网，P12M 按交互原型与集成边界讲，不写成已上线产线。

## 十、本地模型超时放宽（2026-12-16 下午，提交 `dda9ec7`）

背景：用户反馈生成 120 分钟（约 20 题）计划时仍报 `面试计划生成服务暂时不可用：local: Request timed out.`，早间本地 `timeout_s=220`、`max_tokens=3400` 对长计划不够。

改动：

- `services/llm.py`：新增测试阶段下限 `LOCAL_TEST_TIMEOUT_FLOOR_S = 300`；`build_chat_model` 对本地通道取 `max(显式 timeout, 设置页 local_timeout_s, 300)`，业务里写死的短超时不再把本地长输出中途掐断；业务显式更大的值（如计划 900s）继续按大的来。
- `services/interview_plan.py`：本地计划单次 LLM `900s`、总预算 `930s`；本地 JD 单次 `600s`、总预算 `630s`；`_plan_max_tokens()` 改为按题量动态计算——本地 `max(4600, min(12000, 1800 + 题数×420))`（20 题 = 10200，上限 12000）；外部通道当时仍 6400（12-17 实测会截断，已改为动态预算 + 分段生成，见第二十一节）。
- 默认配置：`local_timeout_s` 默认从 180s 调到 600s（`database.py`、`schemas.py`、`admin_settings.py`、前端 `AISettingsSection.tsx`）；生产库 `assistant_runtime_settings` 已写入 `local_timeout_s=600`。
- 前端 / 网关：`learningApi.ts`、`noteAiApi.ts`、`videoApi.ts`、`NotesPage.tsx` 等长请求超时同步放宽；`artifacts/demo-hub/nginx-p2-demo.conf` 与主 nginx 代理超时对齐。
- 测试：新增 `backend/tests/test_local_timeout_floor.py`；实测 120 分钟计划在本地模型下约 264 秒生成 20 题。

> 注意：该下限是**测试阶段**策略。因为当前默认 `local_timeout_s=600`，所有走 `build_chat_model` 的本地调用实际至少等 600s；生产上线前应收紧或按功能分档，避免轻任务失败时用户等过久。详见 `docs/guides/config-tuning-playbook.md`。

## 十一、Celery 等价队列化：RQ + Redis 后台任务（2026-12-16 晚，提交 `e5cde73`）

背景：同步接口只要刷新页面，生成中的请求与结果就全部丢失，且多人使用时任务无法按用户区分。项目原有异步栈是 **RQ 1.16 + Redis**（不是 Celery），本轮复用现有队列底座，语义等价于 Celery + Redis broker，不额外引入 Celery 依赖。

### 11.1 数据与隔离

- 新增 `interview_plan_jobs` 表（迁移 `a1b2c3d4e5f7`，`down_revision=f9a0b1c2d3e4`）：`id`、`user_id`、`kind(plan/jd)`、`status(queued/running/done/failed/cancelled)`、`stage`、`payload/result`（JSONB）、`error`、`attempts`、`quota_used/quota_limit/quota_refunded`、`rq_job_id`、时间字段。
- 部分唯一索引 `uq_interview_plan_jobs_active`：同一 `user_id + kind` 同时只能有一个 `queued/running` 任务（PostgreSQL 与 SQLite 都带 `WHERE status IN ('queued','running')`）。
- 服务 `services/interview_plan_jobs.py`：
  - `submit_interview_job` 先查同用户同 kind 活跃任务，有则返回 `(job, deduped=True)` 且不重复扣额度；否则扣 `ai_daily` 配额、建项，唯一索引冲突时退额度并返回已有任务。
  - `run_interview_plan_job` 用 `UPDATE ... WHERE status='queued'` 原子抢单，写 `attempts+1`、`running/starting`；调用 `generate_plan` / `generate_jd` 并把 `web_search → bank/generating` 写入 `stage`；成功写 `result/done`。
  - 失败且 `attempts < 2` 回 `queued/retry_wait` 并重投；最终失败由 `_fail_job_and_refund` 退额度（`quota_refunded` 保证只退一次）。任务常量：`INTERVIEW_JOB_TIMEOUT_SECONDS=25*60`、`INTERVIEW_JOB_MAX_ATTEMPTS=2`（第十二节已提升为 40 分钟，并补 `progress_text` 流式进度）。
  - `requeue_stale_interview_jobs`（启动恢复，Redis 锁 `ivplan:recovery:lock` TTL 120s）把 `running` 重置为 `queued` 并重投，超重试上限置 failed 退额度；`reconcile_interview_plan_jobs`（运行期对账）检查 RQ job 是否仍为 `QUEUED/STARTED`，孤儿则补投。
  - `latest_job_for_user`、`get_job_for_user` 强制带 `user_id`；`job_to_dict` 合并 `quota: {used, limit}`。
- `quota.py` 新增 `AI_DAILY_QUOTA_NAME = "ai_daily"` 与 `refund_ai_daily_quota(user_id)` 供 worker 退配额。

### 11.2 API 与前端

- `POST /api/interview/plan/generate`、`POST /api/interview/plan/jd` 改为 `202` 只入队，返回任务快照 + `deduped`；额度不足 429，建任务异常 503。
- 新增 `GET /api/interview/plan/jobs/latest?kind=plan|jd` 与 `GET /api/interview/plan/jobs/{job_id}`，均按当前登录用户过滤；非本人任务返回 404「任务不存在或无权查看」。
- 前端 `lib/interviewApi.ts`：新增任务类型与 `isInterviewPlanJobActive`，用 `submitInterviewPlanJob` / `submitInterviewJDJob` 取代旧同步生成函数；`fetchInterviewPlanJob` / `fetchLatestInterviewPlanJob` 传 `cacheTtlMs: 0` 避开 GET 2.5s 缓存。
- `InterviewPlanTab.tsx`：任务状态 + 2s 轮询 + 阶段文案（① 联网检索 → ② 题库参考 → ③ LLM 生成）；挂载时拉取该用户 `latest` 自动恢复进行中任务或已完成结果；轮询失败最多重试 5 次后清本地生成态并提示刷新恢复（后台任务不丢）；`SavedPlanState` 增 `planJobId` / `jdJobId`。`InterviewPage.tsx` 将当前激活 Tab 按账号持久化到 `p2.interview.tab.v1`，刷新后仍停在「AI 面试计划」，不再被弹回常规题。
- worker：`worker.py` 支持 `WORKER_QUEUES=interview_plan` 只消费 `p2:queue:interview_plan`；仅面试 worker 启动时调用 `requeue_stale_interview_jobs()`，并启动每 20s 的 `interview-plan-reconciler`（锁 `ivplan:reconcile:lock`）。`infra/docker-compose.yml` 新增 `interview-worker`（`extends: worker`，覆盖队列/名称/日志环境变量），与转写长任务互不堵塞。

### 11.3 验证与交付

| 项 | 结果 |
| --- | --- |
| 后端全量 pytest（隔离库） | **180 passed，2 skipped**（新增 `test_interview_plan_jobs.py` 6 项：去重/额度、worker 进度、重试退额度、启动恢复、路由 202/latest/跨用户 404） |
| 前端全量 Vitest | **59 文件 / 451 用例通过**（新增 `interviewPlanQueue.test.tsx` 覆盖提交轮询、刷新恢复、失败态、去重提示、JD 恢复） |
| 前端构建 | `npm run build` 通过 |
| 真实 API 端到端（20 分钟 3 题） | 提交 202 → 轮询 3s 到 running/generating → 66s 完成 done，题数 3，配额只扣 1 次 |
| 真实浏览器 120 分钟（20 题） | 点击生成后刷新：页面自动保持在「AI 面试计划」并显示「后台队列任务 88e648be · 正在生成题目」；约 **296s** 完成后页面自动切到结果面板，共 **19 道题 / 120 分钟**，无 timeout；`attempts=1` |
| 部署 | 迁移已应用到生产库（`alembic_version=a1b2c3d4e5f7`），`backend` / `worker` / `interview-worker` 重建运行；提交 `e5cde73` 已推送 main |

> 注：上表为 2026-12-16 面试计划/队列这轮交付时点的基线。同日后续新增「面试安排 + 复盘助手」后，现行全量为后端 31 文件 **184 passed / 2 skipped**、前端 **60 文件 / 454 用例**，Alembic head 推进到 `b2c3d4e5f6a7`（已随容器重建应用到生产库），详见 `docs/interview/2026-12-16-interview-schedule.md`；再后的 v7.3.1 流式修复把前端基线更新为 **60 文件 / 455 用例**、Alembic head 推进到 `c3d4e5f6a7b8`，见第十二节。
>
> 本轮参数与阈值总览见 `docs/guides/config-tuning-playbook.md`；后台任务三套机制见 `docs/guides/background-tasks.md`。

## 十二、本地模型真正流式输出与 120 分钟真实验收（2026-12-16 晚，v7.3.1）

背景：把超时放大到 900s 后，120 分钟 / 20 题在本地模型仍会约 300 秒报 `local: Error code: 502 - fetch failed`；同时用户希望生成时先看到模型正在输出的内容，而不是干等队列跑完。

### 12.1 两处根因与修复

1. **上游网关约 300 秒掐断非流式请求**：Strata 网关 `http://host.docker.internal:47832/v1` 的 Node/undici `fetch` 对非流式响应约 300s 超时，引擎日志显示约 301s 仅生成 ~4777 tokens 即被取消，P2 的 900s 超时救不了。
2. **LangChain 1.8.10 的 `streaming=False` 会让 `.stream()` 退化回 `invoke()`**：`build_chat_model` 原来显式传 `streaming=False`；`BaseChatModel._streaming_disabled` 检测到构造时显式关闭流式后，即使调用 `model.stream()` 也直接走非流式 `invoke()`，所以表面改了流式，实际请求体仍不是 `stream=true`，依旧被网关在 300s 掐断。用本地 mock SSE 探针验证：`streaming=False` 不产生增量；`streaming=True` 时请求体 `stream=true` 且按 chunk 增量返回。
3. **修复**：`_invoke_plan` 与 `_invoke_jd` 调 `build_chat_model` 时显式传 `streaming=provider == "local"`（外部通道保持原行为）；`_local_stream_text(model, prompt, on_delta)` 改调 `model.stream(prompt)` 并在每个增量回调 `on_delta` 累加进度。
4. **实时进度落库**：`interview_plan_jobs.progress_text`（迁移 `c3d4e5f6a7b8`）保存当前尝试的累计输出；worker 的 `on_delta` 按 1.5s 或 240 字符节流写库、只保留尾部 24000 字符；`web_search / bank / generating` 阶段切换与任务完成/失败/重试时清空；`job_to_dict` 返回 `progressText`；前端 `InterviewPlanTab` 轮询时展示尾部 5000 字符实时预览「模型实时输出」并自动滚到底。
5. **超时分层再对齐**：本地计划单次 1800s / 总预算 1830s，JD 1200s / 1230s；`INTERVIEW_JOB_TIMEOUT_SECONDS=40*60`。前端轮询与刷新恢复逻辑不变。

### 12.2 验证结果

| 项 | 结果 |
| --- | --- |
| LangChain mock SSE 探针 | `streaming=False` 时 `.stream()` 不产生增量；`streaming=True` 时 0.06s / 0.56s / 1.06s 分别收到 A/B/C 三块且请求体 `stream=true` |
| 真实短请求（本地 Qwen4） | 第 1.05s 收到首块，5.5s 内 55 个增量块、127 字符 |
| 真实 120 分钟 / 20 题验收（独立脚本，不写 DB / 不扣额度） | 4.9s 首个增量；65s 时 811 块 / 2024 字符；206s 时 2895 块 / 7188 字符；**304.1s 成功完成 20 题**，跨过 300s 未再 502，无超时 |
| 后端全量 pytest | **184 passed，2 skipped**（`test_interview_plan.py` / `test_interview_plan_jobs.py` 补 `streaming=True`、进度写库与清理断言） |
| 前端全量 Vitest / 构建 | **60 文件 / 455 用例通过**；`npm run build` 通过 |
| 数据库迁移 | 生产库 `alembic_version=c3d4e5f6a7b8`，`interview_plan_jobs.progress_text` 列存在 |

### 12.3 同轮界面修复

- 右侧「灵境小助手」展开后主内容区变窄时，共享 `PageTitle` 把标题与副标题压成左侧一列竖排单字，操作区横占一行。已调整 `PageTitle.tsx` 与全局样式：标题区在 `>=640px` 保留 `flex: 1 1 320px` 最小可读宽度、操作区允许整体换行且 `max-width:100%`；`InterviewPage.css` 的 `.iv-title-actions` 同步允许收缩换行。实测 1706×1090、右侧助手展开时标题横向两行可读，操作按钮换到下一行。
- 产品版本升到 `7.3.1`，重新构建后的构建戳同步更新。

## 十三、超时收敛、生成日志与历史记录（2026-12-16 晚，v7.4.0）

背景：流式修复后真实生成已成功，但测试阶段放大的超时仍偏高、生成过程只有容器 stdout 可查、生成过的计划和 JD 无法再次查看/复用/删除。本轮把三项一起补齐。

### 13.1 超时收敛回正常

- `services/interview_plan.py`：本地计划单次 `LOCAL_PLAN_TIMEOUT_S=900s`、总预算 `LOCAL_PLAN_BUDGET_S=930s`；本地 JD `LOCAL_JD_TIMEOUT_S=600s`、总预算 `LOCAL_JD_BUDGET_S=630s`（依据：120 分钟 / 20 题实测 304.1s，保留约 3 倍余量）。
- `services/interview_plan_jobs.py`：`INTERVIEW_JOB_TIMEOUT_SECONDS=20*60`（1200s），覆盖单次 930s 预算 + 检索/入库余量。重试仍是失败后重新入队，每次 RQ job 尝试各有 20 分钟 timeout，最多 2 次尝试；不再是一个 job 包住两次尝试。

### 13.2 持久化生成日志

- 新表 `interview_plan_job_logs`（ORM `InterviewPlanJobLog`，迁移 `d4e5f6a7b8c9`）：`id`、`job_id`、`user_id`、`level`、`event`、`message`、`detail(JSONB)`、`created_at`；索引 `(job_id, created_at)`、`(user_id, created_at)`，外键 CASCADE。
- 服务层 `_append_job_log` 双写：标准 JSON logger（`extra_fields` 带 `job_id/user_id/event/detail`）+ 数据库；日志写失败只降级为标准日志，不打断生成。
- 埋点事件：`submitted`、`enqueued`、`enqueue_failed`、`started`、`stage`、`first_output`、`retry`、`done`、`failed`、`recovered`。失败日志记录 `attempts/error/quotaRefunded`；二次 `_fail_job_and_refund` 不重复写 failed 日志；恢复/对账循环中的日志先收集、事务关闭后再写，避免嵌套事务。日志只记状态与错误摘要，不记 JD/简历正文。

### 13.3 历史记录与管理

- 后端：`list_jobs_for_user`（分页、可按 `kind/status` 筛选、按创建时间倒序）、`list_job_logs_for_user`、`delete_job_for_user`、`job_history_item`（列表不含 result/payload，单任务详情返回 payload 供复用）。新增 `GET /api/interview/plan/jobs`、`GET /api/interview/plan/jobs/{job_id}/logs`、`DELETE /api/interview/plan/jobs/{job_id}`；所有接口强制 `user_id` 过滤，跨用户 404；`queued/running` 任务删除返回 409，已结束任务删除同步删日志。
- 前端：`InterviewPlanTab.tsx` 配置区下方新增「生成历史」面板：类型切换（全部/面试计划/JD 生成）、状态下拉（全部/生成中/排队中/已完成/失败/已取消）、刷新、每页 8 条 + 加载更多；行内「查看结果 / 复用参数 / 日志 / 删除」，删除为行内二次确认且生成中禁用删除；日志展开后读取，生成中任务每 3 秒轮询并在终态自动停；异步请求带 token 归属校验防止旧响应覆盖新界面；提交成功与任务进入终态自动刷新历史。

### 13.4 验证与部署

| 项 | 结果 |
| --- | --- |
| 后端全量 pytest（隔离库） | **185 passed，2 skipped**（`test_interview_plan_jobs.py` 扩展成功路径日志事件序列、重试/最终失败日志、历史列表/筛选/分页/日志/删除/用户隔离路由测试） |
| 前端全量 Vitest / 构建 | **60 文件 / 457 用例通过**（`interviewPlanQueue.test.tsx` 新增筛选+日志+删除、查看结果+复用参数 2 项）；`npm run build` 通过 |
| 数据库迁移 | 生产库 `alembic current = d4e5f6a7b8c9 (head)`，`interview_plan_job_logs` 表/索引/外键存在 |
| 部署 | `backend` / `worker` / `interview-worker` 重建，容器内核对 `INTERVIEW_JOB_TIMEOUT_SECONDS=1200`、`LOCAL_PLAN_TIMEOUT_S=900`、`LOCAL_PLAN_BUDGET_S=930` |
| 产品版本 | `frontend/package.json` / `package-lock.json` 升到 `7.4.0` |

> 旧任务在日志表上线前创建，没有历史日志记录，日志面板显示「这个任务暂时没有日志记录」；v7.4.0 之后新建的任务才有完整事件链。超时参数总览见 `docs/guides/config-tuning-playbook.md`，三套后台机制与日志表说明见 `docs/guides/background-tasks.md`。

## 十四、面试资料档案：JD / 生成题库 / 考生简历（2026-12-16 晚，v7.5.0）

背景：生成历史只记录「每次生成任务」，手动改过的 JD/简历无法沉淀；简历此前仅存在浏览器本地表单，换设备/换账号前没有服务端档案；删除生成任务也会连带丢失结果。v7.5.0 把三类资料抽成独立档案库。

### 14.1 数据模型与接口

- 新表 `interview_archives`（ORM `InterviewArchive`，迁移 `e5f6a7b8c9d0`）：`id`、`user_id`、`kind`（`jd` / `bank` / `resume`）、`title`、`company`、`role`、`salary`、`summary`、`content(JSONB)`、`content_hash`、`source_job_id`、`created_at`、`updated_at`；索引 `(user_id, kind, created_at)`、`(user_id, content_hash)`，唯一索引 `(user_id, source_job_id)`，外键随用户级联删除。与 `interview_plan_jobs` 解耦，删除生成历史不影响档案。
- 服务 `services/interview_archives.py`：`create_archive`（校验 + 去重 + 兜底并发冲突）、`archive_from_job_result`（后台成功自动归档）、`list_archives_for_user`、`get_archive_for_user`、`delete_archive_for_user`。校验：JD 20–8000 字；简历 20–12000 字；题库 plan 必须含非空 `questions`（存前剥离临时 `quota`）；单份序列化后不超过 800KB。同来源任务或同类型同内容哈希复用已有档案并返回 `deduped=true`。
- 接口：`POST /api/interview/archives`（201，手动保存）、`GET /api/interview/archives?kind=&limit=&offset=`（列表不含正文，默认 20 条最大 50）、`GET /api/interview/archives/{id}`（详情带正文）、`DELETE /api/interview/archives/{id}`。全部强制 `user_id` 过滤，跨用户查看/删除一律 404；非法内容 400，非法 kind 422。
- 自动归档：`run_interview_plan_job` 成功路径先生成档案再落 `done`（前端轮询到 done 后刷新档案列表一定能查到）；JD → `jd`（保留联网来源 `jdMeta`），计划 → `bank`（题库），失败只记 warning 不影响任务完成。上传简历解析成功后前端自动调用保存接口归档（同内容去重），手动编辑的 JD/简历/题库可点按钮存入。

### 14.2 前端「资料档案」面板

- 位于配置区与「生成历史」之间：三类标签（JD 档案 / 题库档案 / 简历档案）、刷新、当前类型与总数、每页 8 份 + 加载更多。
- 每行显示类型标签、来源（生成自动归档 / 手动保存）、时间、标题、公司/岗位/薪资，题库额外显示题目数量与摘要；操作：`载入 JD`（回填 JD 正文、补充要求、联网来源与公司/岗位/薪资）、`查看题库`（把归档 plan 载入结果面板并可导出）、`载入简历`（回填简历正文与文件名）、`删除`（行内二次确认，删除不影响当前编辑内容）。
- 手动保存入口：JD 编辑器「存入 JD 档案」、简历编辑器「存入简历档案」、计划结果区「存入题库档案」；内容不足 20 字或题库为空时按钮禁用/提示原因。
- 异步边界：档案列表请求带递增 token 丢弃旧筛选结果；保存/载入/删除共用动作 token 与互斥忙碌态，避免重复副作用；切换用户后请求与状态按用户重新加载。

### 14.3 验证与部署

| 项 | 结果 |
| --- | --- |
| 后端全量 pytest（隔离库） | **188 passed，2 skipped**（新增 `test_interview_archives.py` 3 例：手动三类保存/去重/筛选/详情/删除/用户隔离、非法载荷校验、后台自动归档幂等且删任务后档案保留；`test_interview_plan_jobs.py` 增加 worker 成功自动归档题库断言） |
| 前端全量 Vitest / 构建 | **60 文件 / 458 用例通过**（`interviewPlanQueue.test.tsx` 新增资料档案三类切换、简历载入、题库查看、二次确认删除、手动保存 JD 1 例）；`npm run build` 通过 |
| 数据库迁移与回填 | 生产库 `alembic current = e5f6a7b8c9d0 (head)`，`interview_archives` 表/索引/外键存在；9 条历史成功任务已回填为 JD/题库档案 |
| 浏览器验收（Playwright，1706×1090） | 页面显示 `v7.5.0`；题库档案显示自动归档项并能「查看题库」载入 5 题计划；手动保存简历/删除、手动保存 JD/删除均成功，空态与计数正确；无新增接口报错 |
| 产品版本 | `frontend/package.json` / `package-lock.json` 升到 `7.5.0` |

## 十五、面试助手读屏、生成计划第 N 题定位与知识库接入（2026-12-16 晚，v7.6.0）

背景：v7.5.0 后用户反馈 AI 计划页明明显示着生成后的题目，右侧助手却回答“当前页面没打开具体题目”；说「第二题咋回事」也无法定位到当前生成计划的第 2 题；同时助手缺少「我的题库、项目状态」作为基础知识来源。排查出三处根因：计划页只把表单草稿写进助手上下文、生成结果 `plan.questions` 从未进入页面上下文；前端意图未识别「第N题 / 第N道题」；后端面试页页面上下文被硬截断为 2200 字，且后端没有项目状态和个人档案检索工具。

### 15.1 生成计划结果进入屏幕上下文

- `interviewContextStore` 新增 `planContext`（标题、公司/岗位/薪资、总时长、按题号排列的题目快照：题干/题型/难度/时长/why/assess/followUps/referenceAnswer/answerOutline/bankQuestionId）；`InterviewPlanTab` 监听 `plan` 写入并在切换/清空时清理；`useAssistantPageContext` 订阅该状态。
- `assistantPageContext` 在存在生成结果时输出 `[当前生成计划题目清单]` 与页面规则：禁止回答“当前页面没打开具体题目”，要求按清单题号定位第 N 题；未生成时仍只带表单草稿。前端 `MAX_CONTEXT_CHARS` 从 9000 提升到 12000。
- 后端 `chat_agent` 在面试页把 `page_context_limit` 从 2200 提升到 12000（其他页面仍 2200）。20 题计划格式化后约 6–7k 字，完整装入上下文。

### 15.2 意图识别与面试页兜底

- 前端 `clientPrompts.ts` 新增 `INTERVIEW_QUESTION_ORDINAL_RE`，把「第N题 / 第N道题 / 第N个题」识别为面试题追问；媒体端与 Lite 的面试提示词模板同步更新，明确当前计划第 N 题优先按生成清单定位。
- 后端 `chat_agent` 新增 `_is_interview_page_context` / `_effective_intent`：在面试页面若意图为 None/chat/knowledge-qa/question-answer，自动按 `interview-question` 走面试教练工具与提示词（`note-save` 等写动作意图不抢占）。
- 强化面试教练与 AI 计划页专项提示词：遇到 `[当前生成计划题目清单]` 必须先按题号作答，并优先结合项目真实状态与题库原题。

### 15.3 项目状态与个人题库/档案知识库

- 项目状态：新增只读服务 `services/interview_projects.py`，读取 `backend/app/data/interview_projects.json`；该 JSON 由前端 `frontend/src/data/interview/projectProfiles.json` 作为唯一事实源同步（Dockerfile 构建时复制），`projectProfiles.ts` 改为 import JSON。新增工具 `get_project_status(project_id, query)`；`interview_library.format_question` 为项目题自动追加「我的项目真实状态（不能吹的边界）」，`format_question_brief` 增加项目 ID；容器实测 `project_profile_count() == 23`。
- 个人档案：新增工具 `search_my_interview_archives(kind, query, archive_id)`，按 ContextVar 当前用户 ID 严格隔离检索 `interview_archives` 中保存的题库/JD/简历；支持列出最近档案、关键词/题号检索、按 `archive_id` 看详情。
- 工具治理：`tool_registry.py` 注册 `get_project_status`（无需登录）与 `search_my_interview_archives`（`requires_login=True`）；`skills.py` 的 `interview-coach` / `lite-interview-coach` 升到 1.2.0 并挂入两个新工具，`max_total_tool_calls` 提到 6；`ALL_TOOLS` 达到 20 个（不含 `ask_user`）。

### 15.4 验证与部署

| 项 | 结果 |
| --- | --- |
| 后端全量 pytest（隔离库） | **191 passed，2 skipped**（新增 `test_interview_assistant_context.py` 3 例：面试页有效意图与长上下文保留、项目状态/题库真实状态注入、个人档案按 user_id 隔离；同步更新 `test_tool_governance.py`、`test_video_reference_intents.py`） |
| 前端全量 Vitest / 构建 | **60 文件 / 459 用例通过**（补充 `assistantPageContext.test.ts`、`chatIntent.test.ts`、`interviewPlanQueue.test.tsx` 断言）；`npm run build` 通过 |
| 部署 | 后端镜像重建并重启 backend / worker / interview-worker，健康检查通过；容器内 `project_profile_count() == 23`；首页返回 7.6.0 与 `index-DtMULm0p.js`；无新增数据库迁移 |
| 浏览器验收 1（Playwright，AI 计划页） | 登录 `uiqa`，进入 AI 面试计划 → 题库档案 → 查看题库（5 题归档计划），发送「第二题咋回事」：请求 `intent=interview-question`，`page_context` 含 `[当前生成计划题目清单` 与 `第2题`、不再含“当前没有打开具体题目”；助手回答“第2题｜项目追问｜中档｜约6分钟（原题库 X-MINE-09）”即 SlimTrack 多租户 FastAPI+Redis 缓存一致性题，并给出解释与追问。截图 `.ui-audit/v760-assistant-q2.png` |
| 浏览器验收 2（Playwright，面试页） | 问「P12 项目现在做到什么程度了？简单说三点」：助手调用 1 次工具，回答 P12 真实状态（三类执行器、S1–S8 闸门/暂停恢复/人工审批、证据链回放、MinIO/S3 元数据分离、P12M 六视角原型）并明确边界“本地开发版本，未部署公网；P12M 别说已上线产线” |
| 产品版本 | `frontend/package.json` / `package-lock.json` 升到 `7.6.0` |

## 十六、出题结果缓存、统一对象缓存与版本 / 事件日志（2026-12-16 晚，提交 `d5de91f`）

背景：同用户重复生成同一岗位 / 同一份简历的 JD 与计划会再次联网检索、查题库并调用 LLM，浪费等待时间与每日 AI 额度；题库、画像、联网搜索各自维护缓存客户端；数据库存在重复索引；产品版本、提示词版本与日志格式分散在各模块。

### 16.1 出题结果缓存

- 新增 `services/interview_generation_cache.py`：按「用户 + 规范化输入 + 提示词版本 + 结果结构版本 + 题库数据版本 + 模型路由指纹」生成指纹与缓存 key，kind 分 `plan / jd`，默认 TTL 7 天（`INTERVIEW_GENERATION_CACHE_TTL=604800`，开关 `INTERVIEW_GENERATION_CACHE_ENABLED=true`）。
- 规范化：文本去首尾 / 压缩空白保留段落；`styles` 归一化后排序（顺序不影响 key）；模型路由指纹取策略与各通道 model/base_url（不含密钥），通过调用方已有 `db` 会话读取运行时设置快照，不额外建连查库。
- 提交路径 `submit_interview_job`：活跃任务去重之后查缓存，命中则**不扣额度、不入队**，直接写入 `status=done / stage=done / cache_hit=true / reused_from_job_id=来源任务` 的任务并自动归档，写 `cache_hit` + `done` 日志；缓存任务落库失败回滚并继续正常路径。
- worker 路径 `run_interview_plan_job`：抢单后再查一次缓存（覆盖排队期间其他任务已写入），命中则 `_finish_job_from_cache`，退回提交时已扣额度并置 `quota_refunded=true`，不再调用模型；正常生成成功后写入缓存。
- 前端：`InterviewPlanJob` 新增 `cacheHit / reusedFromJobId / promptVersion / resultVersion`；提交返回 `done` 时立即 `applyPlanJob / applyJdJob` 并提示「已复用上次生成结果（共 N 道题），未重新调用模型、未消耗 AI 额度」。历史列表项同步返回版本与缓存字段；`quota_refunded=true` 时不再注入 quota 快照。

### 16.2 统一对象缓存

- 新增 `services/cache_store.py`：L1 进程内 256 条 / 16MB / 单条 TTL 上限 60s + L2 Redis（连接 0.15s、读 0.2s、失败熔断 20s）；单条 ≤ 2MB；统一 `cache_key / lookup / put / remember / forget / clear_local / clear_all / stats`；任何故障降级为 miss 不抛错。
- `interview_library`（题库元信息 3600s、列表 600s、单题 / 知识 1800s、计划题库参考 3600s）、`profile`（300s，写入后 `invalidate_profile_cache`）、`web_search_mcp`（600s，空结果不缓存，命中返回 `fromCache: true`）全部迁移到 `cache_store`；`data_version()` 内容哈希作为题库缓存版本。
- `api_cache` 仍负责 GET 路由响应缓存；档案列表 / 详情 GET 新增 `@cached_api("interview_archives", ttl=30)`，新建 / 删除后 `bump_api_cache("interview_archives", user_id=...)`。

### 16.3 数据库结构

- 迁移 `f6a7b8c9d0e1`（`down_revision=e5f6a7b8c9d0`）：`interview_plan_jobs` 增加 `input_hash / prompt_version / result_version / cache_hit / reused_from_job_id`；新增 `system_event_logs` 及三个查询索引；`DROP INDEX IF EXISTS` 清理 19 个候选冗余索引名（线上实际 `ix_*` 索引 114 → 98）。
- 模型去掉 11 处 `primary_key=True, index=True` 的重复主键索引，并移除被复合 / 唯一索引覆盖的单列索引（`AssetRepository.slug`、`InterviewPlanJob.user_id`、`InterviewArchive.user_id`、`InterviewAttempt.user_id/created_at`、`InterviewCardState.user_id`、`InterviewQuestionReport.user_id/question_id`）。
- `app/migrations.py` 新增 `_ensure_interview_generation_cache` 幂等补列 + 确保事件日志索引，接入 `upgrade_postgres` / `upgrade_postgres_lite`，兼容 Lite 启动路径。

### 16.4 版本与日志

- 新增 `app/core/versions.py`：`app_version()` 优先 `P2_APP_VERSION` / `APP_VERSION`，其次读 `frontend/package.json`，容器内回退 `FALLBACK_APP_VERSION=7.6.1`（测试校验与 `package.json` 一致）；统一 `API/OBJECT_CACHE_SCHEMA=v1`、`EVENT/JOB_LOG_SCHEMA=v1`、`INTERVIEW_PLAN_PROMPT_VERSION=ip-plan-2026.12.16.1`、`INTERVIEW_JD_PROMPT_VERSION=ip-jd-2026.12.16.1`、`INTERVIEW_RESULT_SCHEMA_VERSION=1`。FastAPI 版本、`/health`、`/api/ops/health` 改读 `app_version()`。
- 新增 `app/core/event_log.py`：`write_log` 写 `p2.event` JSON 日志，`record_event` 可选持久化 `system_event_logs`（敏感键脱敏为 `<redacted>`，字符串截断 500）；任务日志 `_append_job_log` 改为 `write_log(persist=False)` + 原 `interview_plan_job_logs`，新增 `cache_hit` 事件；归档创建 / 删除、面试安排增改复盘删、清缓存分别写 `archive.*`、`schedule.*`、`cache.cleared`。
- 管理端：`/api/admin/cache/stats` 返回 `object_cache`；`/api/admin/cache/clear` 清 API 缓存 + 对象缓存并写事件；新增 `/api/admin/versions`、`/api/admin/event-logs?category=&event=&limit=`。

### 16.5 验证与部署

| 项 | 结果 |
| --- | --- |
| 后端定向回归 | 85 项通过：`test_interview_plan_jobs.py` / `test_interview_library.py` / `test_api_cache.py` 33 项 + 档案 / 安排 / 计划 / 助手上下文 / 管理健康 / ops / LLM 缓存 / 检索缓存 / 记忆缓存 43 项 + 新增 `test_interview_generation_cache.py` 9 项 |
| 前端 | `npm run build` 通过；面试相关 Vitest 22 项通过 |
| 迁移与线上 | 生产库 `alembic_version=f6a7b8c9d0e1`；`system_event_logs` 与 `interview_plan_jobs` 新列存在；`ix_*` 114 → 98；后端镜像重建并重启 `backend / worker / interview-worker`；`/health` 返回 `version=7.6.1` |
| 全量测试 | 全量后端套件本轮未跑完（约 35% 手动终止），涉及模块均已定向通过 |

> 完整细节（缓存接口、命中路径、字段清单、管理接口、后续扩展注意）见 `docs/architecture/2026-12-16-cache-version-logging.md`；迁移链更新见 `docs/guides/migrations.md`；版本 / 日志口径见 `docs/guides/versioning.md`、`docs/guides/logging.md`。

## 十七、面试计划输入项明确化：公司/团队/地址、多岗位融合与多种薪资写法（2026-12-16 晚）

背景：AI 面试计划表单里「目标公司/团队」「岗位名称」「薪资范围」提示偏简略，用户填 `深圳`、`AI应用开发或者FDE`、`23-50K` 这类内容时，页面没有说明字段可承载团队/地址、多岗位融合与不同薪资口径；后端提示词与检索词也基本按单一岗位、单一月薪格式处理。

- 表单字段：
  - `目标公司 / 团队 / 地址`：公司、团队、办公地址或城市写在一起即可（可只填城市），用于 JD 地点与通勤/驻场判断，缺失时 AI 不编造门牌街道。
  - `岗位名称 / 融合方向`：支持多岗位融合（`A 或 B`、`A/B`、主岗+兼岗）和常见改写/缩写（如 FDE、LLM 应用开发、Agent 开发）；AI 先判断主岗、兼岗与同义改写，再生成 JD 和题。
  - `薪资范围 / 写法不限`：支持月薪/年薪/日薪/时薪、K/万/W、13–16 薪、以上/起/面议；保留用户原文口径，并折算月薪校准岗位级别。
  - 三个输入框下增加 `.ip-field-hint` 说明行（11px、`--text-muted`、固定最小高度防跳动；900px 以下取消最小高度）；原有 placeholder 中的示例子串保留，兼容既有测试。
- 新增 `backend/app/services/interview_input_analysis.py`：
  - `analyze_role`：仅按顶层括号外分隔符拆多岗位（括号里的 `Python 或 Go` 不拆），岗位别名归一（AI 应用 / Agent 开发、FDE 等），输出主岗/兼岗、是否多岗位与改写说明；`AI/ML 工程师` 不误判为多岗位。
  - `parse_salary_text`：支持 `23-50K`、`23-50K·14薪`、`2.3-5万/月`、`年薪 30-60 万`、`30-60W/年`、`25K 以上`、`300-500 元/天`、`80-120 元/小时`、`面议`，折算月薪 K、年包万与常见薪数，并按月薪上限划分级别。
  - `salary_equivalent`：判断不同写法折算后是否等价。
- 生成链路：
  - `interview_plan.py`：`_salary_guidance` / `ensure_requested_salary` 改用薪资解析结果，JD 标题或开头概览保留用户薪资原文口径，模型改写或漏写时纠偏/插入，不改动市场行情、团队人数等正文。
  - JD 提示词按「公司 / 团队 / 地址」写入地点概览且不编造门牌；多岗位融合时标题/首段点明复合岗并覆盖各方向。
  - 计划提示词要求 `jobSummary` 先说明单岗位 / 同义改写 / 多岗位融合及主岗兼岗权重，`competencyWeights` 与题目同时覆盖公共能力和差异化能力；薪资只用于校准级别。
  - `web_search_mcp.py` 的 `build_job_queries` 按主岗/多岗位/归一岗位生成 2–3 条检索词，「面议」不拼入检索。
  - `core/versions.py` 提示词版本更新为 `INTERVIEW_PLAN_PROMPT_VERSION=ip-plan-2026.12.16.2`、`INTERVIEW_JD_PROMPT_VERSION=ip-jd-2026.12.16.2`，触发缓存指纹更新；结果结构版本仍为 `1`。
  - `configs/prompts/clientPrompts.ts` 两套 `interview-plan` 提示词同步说明字段能力。
- 验证与部署：
  - 后端定向：`test_interview_plan.py` + `test_interview_library.py` 37 passed；`test_interview_plan_jobs.py` + `test_interview_archives.py` 10 passed（新增多岗位/括号、9 种薪资、JD/计划提示词、薪资 guard、多岗位检索词测试）。
  - 前端：`interviewPlan.test.tsx` 等 3 文件 50 passed；`tsc --noEmit -p tsconfig.app.json` 通过；`npm run build` 通过。
  - 部署注意：compose 中前端容器把宿主机 `frontend/dist` 绑定挂载到 `/usr/share/nginx/html`，只重建镜像不会更新页面；本次额外执行本地 `npm run build` 更新 `frontend/dist` 后，线上 12302 切到新 chunk `InterviewPlanTab-CsCl4uIh.js`。
  - Playwright 验收（本地管理员账号）：三个新 label 与说明行全部出现，填入 `深圳南山 · 某电商公司 · AI 应用团队` / `AI应用开发或者FDE` / `23-50K·14薪` 后桌面与 390px 移动端无横向溢出、无页面报错；截图 `.ui-audit/plan-input-top-desktop.png`、`.ui-audit/plan-input-top-mobile.png`。

## 十八、面试 Agent 快捷通道出题：本地 LLM / 外部 LLM 显式选择（2026-12-16 晚）

背景：面试 Agent 页标题下方新增两个快捷入口，希望可以直接指定「本地 LLM 出题」或「外部 LLM 出题」，不再只依赖系统自动策略；高阶外部模型可能排出更好的题目顺序与追问链。

### 18.1 接口与后端路由

- `GenerateJDIn` / `GeneratePlanIn` 新增 `llm_provider`：`auto`（默认，保持旧行为）、`local`、`external`；非法值返回 422。
- `app/services/interview_plan.py` 新增 `LLM_PROVIDER_MODES`、`normalize_llm_provider`、`provider_order`、`provider_display_label`：
  - `auto` 走既有 `fallback_order()`（按系统配置双通道优先级）；
  - 显式 `local` / `external` 时 `provider_order` 只返回该单通道，**严格不跨通道兜底**；失败提示明确「指定使用本地/外部 LLM 生成…失败（不会切换到其他通道）」。
  - `generate_jd` / `generate_plan` 透传 `llm_provider`，最终结果的 `provider` / `model` 记录实际执行通道与模型名。
- 任务与历史：
  - 提交 payload 持久化 `llm_provider`；`job_to_dict` 返回 `llmProvider`；`job_history_item` 返回 `llmProvider`（请求通道）、`provider`（实际通道）、`model`（实际模型）。
  - worker 调用 JD / 计划生成时透传请求通道；提交、开始、完成、缓存命中日志均记录通道信息，完成日志写明实际 `provider` 与 `model`。
  - 同一用户重复提交命中活跃任务时，前端会自动把通道选择器同步为活跃任务通道，并提示「如需换通道，等它结束后再提交即可」。

### 18.2 缓存与指纹隔离

- 出题缓存指纹的规范化 payload 增加 `llmProvider`，`_model_route(runtime, llm_provider)` 增加 `["requested", requested]` 并对显式通道强制单通道路由；同输入下 `auto` / `local` / `external` 的 `cacheKey` 互不相同，避免本地与外部结果串缓存。
- 缓存命中直接复用时，日志和响应沿用缓存结果内的实际 `provider` / `model`。

### 18.3 前端交互

- `InterviewPage` 标题操作区在「AI 面试计划」左侧新增一组快捷按钮：`本地 LLM 出题`、`外部 LLM 出题`；点击后设置 `quickPlanRequest={provider, nonce}` 并切到「AI 面试计划」标签。
- `InterviewPlanTab`：
  - 计划页提交栏新增「模型通道」三选一：自动策略 / 本地 LLM / 外部 LLM；默认自动策略跟随系统双通道，显式选本地或外部后只走该通道，失败不会静默切换。
  - 收到 `quickRequest` 后锁定通道并按当前表单/草稿直接发起生成；使用 `quickHandledNonceRef` 防止重复提交，父组件在 `onQuickRequestHandled` 清空请求。
  - 选择器状态持久化到当前浏览器 `SavedPlanState.llmProvider`；刷新恢复活跃任务、历史记录复用参数、dedupe 命中活跃任务时都会同步选择器通道。
  - 生成中步骤/阶段文案、结果 meta、JD 状态行、历史记录标签均显示请求通道或实际模型通道（例如 `外部 LLM · deepseek-v4.1-flash`）。
- `frontend/src/lib/interviewApi.ts`：新增 `InterviewPlanLLMProvider = 'auto' | 'local' | 'external'`；`submitInterviewJDJob` / `submitInterviewPlanJob` 入参 `llmProvider?`（请求体 `llm_provider`）；`InterviewPlanJob` 增加 `llmProvider?`；历史项增加 `llmProvider? / provider? / model?`。

### 18.4 测试与验收

| 项 | 结果 |
| --- | --- |
| 后端定向回归 | `pytest tests/test_interview_plan.py tests/test_interview_plan_jobs.py tests/test_interview_generation_cache.py tests/test_interview_archives.py -q` → **42 passed**（覆盖通道路由、显式单通道不兜底、缓存指纹隔离、接口校验、worker 透传、历史字段） |
| 前端类型检查 | `npx tsc --noEmit -p tsconfig.app.json` 通过 |
| 前端 Vitest | `interviewPlan.test.tsx` + `interviewPlanQueue.test.tsx` → **22 passed**（新增：外部通道提交 body `llmProvider=external`、加载/结果通道与模型展示、快捷请求只自动提交一次、历史通道标签、复用参数回填通道） |
| 构建与部署 | 本地 `frontend/npm run build` 通过，新 chunk `InterviewPlanTab-UC2wEnMd.js`；后端镜像重建并重启 `backend / worker / interview-worker / frontend` |
| 浏览器验收（Playwright，路由拦截 Mock 不触发真实模型） | 面试 Agent 顶部出现「本地 LLM 出题 / 外部 LLM 出题」；点击外部快捷按钮后自动切到计划页、通道选中外部、POST body `llm_provider=external`；Mock 结果页显示 `外部 LLM · deepseek-v4.1-flash`、题目正常渲染；历史记录列表显示 `外部 LLM · deepseek-v4.1-flash`；1440px 与 390px 移动端无横向溢出、无 pageerror；截图 `.ui-audit/plan-provider-loading.png`、`plan-provider-result.png`、`plan-provider-mobile.png` |

> 说明：浏览器验收仅对前端真实产物做交互验证，出题接口由 Playwright 路由拦截返回 Mock 结果，未产生真实外部模型费用；真实通道路由与严格不跨通道兜底由后端单测覆盖。

## 十九、聊天与出题模型快捷选型：本地 Qwen4 / DeepSeek V4.1 / Qwen3.8 27B（2026-12-16 晚）

背景：聊天助手和面试出题都希望能在界面里快捷选择具体模型，而不是只切「本地/外部」通道。外部平台（书生·端砚 `https://discovery-api.intern-ai.org.cn/v1`）实测可用模型 10 个：`Agents-A1`、`Atria-Dawn`、`Sage-A1.5`、`Sage-A1.5-Taiyi`、`Sage-S2.1-Flash`、`deepseek-v4.1-flash-1017`、`glm-5.3`、`intern-s2`、`kimi-k3.1-pro`、`qwen3.8-27b`。出题场景实测结论：`deepseek-v4.1-flash-1017` 约 1.7s 响应快；`qwen3.8-27b` 关闭思考后约 2.0s 返回合法 JSON，作为端砚备选；`Sage-S2.1-Flash` 对 thinking-disabled 参数会 400 且容易输出长 reasoning，不作为默认；`kimi-*` 只接受 `temperature=1`；`Sage-A1.5-Taiyi` 不接受 `reasoning_effort`。

### 19.1 模型能力适配与单次覆盖

- `app/services/llm.py`：
  - `resolve_config(provider, temperature, model_override)` 与 `build_chat_model(..., model=...)` 支持单次模型名覆盖；只覆盖模型名，地址、密钥、超时、重试仍跟随该通道设置。
  - 端砚网关按模型能力下发参数：`kimi-*` 强制 `temperature=1.0`；仅 `deepseek-v4.1*`、`qwen3.8*`、`agents-a1*`、`atria-dawn*`、`sage-a1.5*`（排除 taiyi）附加 `thinking={"type":"disabled"}` 与 `reasoning_effort="none"`；其他模型不传额外参数，避免 400。
  - 外部默认主力模型在运行时设置数据库里由 `Sage-S2.1-Flash` 切到 `deepseek-v4.1-flash-1017`（`.env` 同步为同一值）。
- 聊天选型透传：`AssistantChatCreate` 新增 `llm_provider: auto|local|external`、`llm_model`；`chat_agent.AgentContext` 与 `/chat`、`/chat/stream` 透传；`_chat_provider_order` 显式通道严格单通道、`auto` 才双通道兜底；`_chat_model_override` 只对显式通道生效；done 事件与 `AgentRun.model` 记录实际使用模型。
- `GET /api/assistant/llm-options`：登录用户可读的只读模型目录，不返回密钥；外部模型列表动态拉取 `/models` 并做 5 分钟进程内缓存，失败回退内置目录 + 当前设置模型；返回本地/外部当前模型、目录、`interview_recommended` 三项推荐（本地 Qwen4 / DeepSeek V4.1 Flash / Qwen3.8 27B）与 `chat_defaults`。

### 19.2 面试出题 `llm_model` 全链路

- `GenerateJDIn` / `GeneratePlanIn` 新增 `llm_model`（最长 120 字），任务 payload 持久化；`job_to_dict` / `job_history_item` 返回 `llmModel`；worker 调 `generate_jd` / `generate_plan` 透传 `llm_model`。
- `interview_plan.py`：新增 `normalize_llm_model`；仅显式 `local`/`external` 时把请求模型应用到 `resolve_config` 与 `build_chat_model`，`auto` 忽略请求模型；返回结果 `model` 为实际模型名；兼容旧测试 monkeypatch（无覆盖时不传额外关键字参数）。
- 出题缓存：规范化 payload 增加 `llmModel`，`_model_route(runtime, llm_provider, llm_model)` 同时按通道与请求模型隔离，避免同通道不同模型串缓存；不同模型出题会各自命中自己的缓存。

### 19.3 前端交互

- 聊天助手面板（`AIChatPanel`）：标题下方新增快捷模型选型条，包含「自动 / 本地 / 外部」三态切换与模型下拉；选择持久化到 `localStorage`（`p2.assistant.llmPref.v1`）；目录加载后自动校正失效模型（外部默认 `deepseek-v4.1-flash-1017`，本地跟随配置 `qwen4-35b-a3b-compact`）；发送与 HITL 续跑都会透传 `llm_provider` / `llm_model`；聊天头部显示当前通道与模型（如 `外部 · DeepSeek V4.1 Flash`）。
- 面试计划页（`InterviewPlanTab`）：保留通道三选一，新增「出题模型」推荐 chips（本地 Qwen4 / DeepSeek V4.1 Flash / Qwen3.8 27B）与「更多外部/本地模型」下拉；选择持久化到 `SavedPlanState.llmModel`；提交、刷新恢复活跃任务、dedupe 恢复、历史复用参数均同步模型；顶部「外部 LLM 出题」快捷按钮默认带 `deepseek-v4.1-flash-1017`；生成中阶段文案显示通道与模型。
- 设置页（`AISettingsSection`）：外部模型选择框下方新增常用外部模型快捷 chips（DeepSeek V4.1 Flash、Qwen3.8 27B、Sage-S2.1 Flash、GLM-5.3、Kimi K3.1 Pro），点击即更新待保存的外部模型，继续走现有 PUT 保存与密钥掩码逻辑。
- `frontend/src/lib/videoApi.ts` / `interviewApi.ts` 同步新增 DTO 与 `llmModel` 字段。

### 19.4 测试、部署与验收

| 项 | 结果 |
| --- | --- |
| 后端定向回归 | `pytest tests/test_interview_plan.py tests/test_interview_plan_jobs.py tests/test_interview_generation_cache.py tests/test_interview_archives.py tests/test_llm_cache_usage.py -q` → **49 passed** |
| 前端类型检查 | `npx tsc --noEmit -p tsconfig.app.json` 通过 |
| 前端 Vitest | `interviewPlanQueue.test.tsx` + `interviewPlan.test.tsx` → **22 passed**（外部提交断言新增 `llmModel=deepseek-v4.1-flash-1017`） |
| 接口实测 | 登录后 `GET /api/assistant/llm-options` 返回 10 个外部模型、本地 `qwen4-35b-a3b-compact`、三项出题推荐；数据库 `external_model` 已由 `Sage-S2.1-Flash` 切为 `deepseek-v4.1-flash-1017` |
| 构建与部署 | 前端 `npm run build` 通过；后端镜像 `docker compose build backend` 重建并启动 `backend / worker / interview-worker / frontend` |
| 浏览器验收（Playwright，路由拦截 Mock） | 聊天助手模型条可见，切外部默认 `deepseek-v4.1-flash-1017`，头部显示「外部 · DeepSeek V4.1 Flash」，改选 `qwen3.8-27b` 后发消息请求体为 `llm_provider=external`、`llm_model=qwen3.8-27b`；面试计划三枚推荐 chips 可见，点 Qwen3.8 27B 后下拉值为 `qwen3.8-27b`，快捷外部出题提交 `llm_provider=external`、`llm_model=deepseek-v4.1-flash-1017`；设置页 5 个常用外部模型 chips 可见；390px 无横向溢出、无 pageerror；截图 `.ui-audit/chat-model-picker.png`、`settings-external-chips.png`、`plan-model-presets.png` |

> 说明：浏览器验收采用 Playwright 路由拦截 Mock，不产生真实外部模型费用。

## 二十、2026-12-17 补记：出题模型退避与缓存口径

- **显式通道严格单通道**：第十八、十九节的快捷选型在提交时传入 `llm_provider` / `llm_model`；显式选 `local` 或 `external` 时 `provider_order` 只有该通道，失败不会跨通道偷偷切换或计费；只有 `auto` 才按 `fallback_order` 与 `llm_usage_policy` 兜底。
- **重试与预算**：面试计划 / JD 本地通道 `max_attempts=1`（不重试），计划单次 900s / 总预算 930s，JD 600s / 630s；外部通道按设置默认 3 次、指数退避 1.0→8.0s，429 按 `max(5s, Retry-After, 指数退避)` 计算并封顶 30s（provider 共享冷却单次封顶 10s）。模型重试耗尽后才落到 `interview_plan_jobs` 的最多 2 次 job 级重试（每次 20 分钟、独立重新入队）。
- **缓存指纹已包含选型**：`interview_generation_cache` 的 `modelRoute` 会纳入快捷选型的 `llmProvider` / `llmModel` 覆盖；换模型或换通道不会误用旧缓存结果。完整字段见 `docs/architecture/2026-12-16-cache-version-logging.md` 第 2.1 节。
- **检索侧环境影响**：出题过程中的联网/题库检索仍会用到 SiliconFlow embedding / rerank；遇到 429 时由客户端 RPM/TPM 限流与退避保护，失败分别降级纯词法或 LLM listwise，不会让出题任务直接报错。
- **统一说明**：模型错误分类、节流、退避、跨通道规则与各业务调用矩阵统一见 [2026-12-17-model-backoff-strategy.md](../architecture/2026-12-17-model-backoff-strategy.md)。

## 二十一、2026-12-17 补记：外部模型出题不能只换 API

背景：本地 Qwen4 生成 120 分钟（20 题）计划正常，但显式选择外部 `deepseek-v4.1-flash-1017` 时连续两次报 `模型返回的 JSON 不合法：Expecting ',' delimiter: line 158 column 6 (char 12839)`。排查确认不是 API 地址或密钥问题，而是外部出题链路沿用本地假设：

- 旧 `_plan_max_tokens("external", 20) = 6400`，但 DeepSeek 非紧凑提示词输出实测 `finish_reason=length`、`output_tokens=6400`、约 12.7k 字符，JSON 在题目中途被截断；同一提示词把预算放到 12000 可完整返回 20 题（`output_tokens=11695`，约 27s）。
- 外部模型还会输出 BOM、尾随逗号、字符串内换行、JSON 后附加解释等本地提示词里很少见的噪声。
- 外部单次调用超时旧值 120s，长输出边界太紧。

改动（`services/interview_plan.py`）：

- **外部独立输出预算**：`_plan_max_tokens("external", 题数) = max(8000, min(16000, 2200 + 题数×540))`；外部计划单次超时 `EXTERNAL_PLAN_TIMEOUT_S = 180s`，不再复用 120s。
- **长计划分段生成**：目标题数 > 10 时拆两段——第 1 段生成计划框架 + 前半题，第 2 段只续写剩余题目 JSON 数组，代码层按顺序合并 `questions`；每段预算 `max(5500, min(9000, 2000 + 题数×560))`，并在第二段提示中带上前半题标题防止重复。单次生成若仍因 `finish_reason=length` 截断，题数 > 4 会自动改走分段再试一次。
- **解析更宽容**：`parse_json_object` 支持 BOM、代码围栏、前后解释文字、`strict=False`（字符串内换行）、尾随逗号，以及 `raw_decode` 只取第一个 JSON 对象；截断不硬修，明确抛出含 `finish_reason=length`、字符数、`output_tokens` 的错误。
- **日志可排查**：外部每段解析成功记录 `finish_reason / chars / output_tokens`；失败错误带段号与 token 数。
- **版本与缓存**：`INTERVIEW_PLAN_PROMPT_VERSION` 递增为 `ip-plan-2026.12.17.1`，使旧的截断失败口径与旧缓存 key 自然隔离。

验证：

- 单测：`tests/test_interview_plan.py` 25 passed（新增外部动态预算、JSON 噪声修复、20 题两段合并、截断错误信息）；相关 5 文件 52 passed。
- 真实外部模型复现（同一份失败任务输入，20 题）：单次 12000 预算返回 20 题、`finish_reason=stop`；分段方案约 24.2s 返回合并 20 题，`normalize_plan` 后题数 20、timeline 合计 120 分钟。
- 已重建并重启 `backend / worker / interview-worker`。

## 二十二、2026-12-17 补记：生成题加入题库（个人新题收藏）

背景：此前生成模拟面试计划成功后，`archive_from_job_result()` 只会自动写一份 `interview_archives(kind='bank')` 资料档案，并不会进入真正的题库；真正题库仍是只读静态 JSON（428 题）。本轮落地「生成题加入题库」第一阶段：新题写入 PostgreSQL 个人新题区，静态题库保持不动，题库读取层按当前用户合并展示。

### 22.1 数据模型与接口

- 新增迁移 `a7c8d9e0f1a2`（`down_revision=f6a7b8c9d0e1`）：新建 `interview_questions` 表，字段包括 `id`（`NEW-` 前缀）、`user_id`、`zone='new'`、`status`、`track`、`type`、`difficulty`、`source='AI生成'`、`title / question / answer`、`group_key / group_label / resume_group / resume_group_label / chapter`、`tags / rubric / follow_ups / extra`（JSONB）、`content_hash`、`created_at / updated_at`；索引覆盖 `user_id`、`user_id + created_at`、`user_id + track`，唯一约束 `user_id + content_hash`。
- 新增服务 `services/interview_custom_questions.py`：题干归一化（去空白、转小写）后 SHA-256 去重；同一用户重复加入同一题干幂等返回已有题号（`created=false`）；题型支持中英文别名归一（`场景/手写题/项目追问` 等），自动推断 `track`：代码/手写 → `handwrite`、项目 → `project`、其余 → `general`；自动生成 `resumeGroupLabel`（公司 · 岗位）与标签；写入 `system_event_logs`（`interview_question.question.added`）。
- 新增接口 `POST /api/interview/questions`：接收 `question / title / type / difficulty / referenceAnswer / answerOutline / assess / followUps / tags / why / company / role / planTitle / sourceJobId`，返回 `{created, item}`；缺少参考答案返回 400，题干过短 422。
- 题库读取层 `interview_library` 的 `library_meta / list_question_summaries / question_detail / random_question / search_library / get_question` 支持 `extra_questions` 参数：当前用户新题合并后排在静态题库之前，避免静态 428 题超过单页上限 400 时新题被挤到分页外；列表摘要新增 `zone / createdAt / updatedAt` 字段。相关题库路由统一传入当前登录用户的新题列表，其他用户不可见。
- 本轮暂不做：新题编辑/下架、引用子表、旧 428 题迁入数据库、AI 生成题自动入库（仍需用户点按钮确认）。

### 22.2 前端交互

- `InterviewPlanTab`：每道生成题卡片新增「加入题库」按钮，加入后变「已在题库」并显示 `新题收藏 · NEW-xxx` 标签；题目区顶部新增「全部加入题库」（逐题顺序写入、跳过已加题、失败可单题重试）。加入状态按当前账号保存在本机浏览器 `p2.interview.plan.bankAdds.v1`，刷新/切换历史后仍能识别；请求失败通过页面 `ip-alert-ok / notice` 提示。
- `QuestionBankTab` / `QuestionDrawer` / 类型与文案：新增来源 `AI生成`（筛选可选、来源标签「AI 生成 · 新题收藏」）、分组 `custom`（分组筛选「新题收藏」）；新题详情页脚显示「新题收藏 · AI 生成」，参考答案折叠展示，评分点 / 常见追问来自生成计划。
- `lib/interviewPlanFavorites.ts` 增加加入题库本地记录读写；`lib/interviewApi.ts` 增加 `addInterviewQuestion()`。

### 22.3 测试、部署与验收

| 项 | 结果 |
| --- | --- |
| 后端定向回归 | 64 passed：新增 `test_interview_custom_questions.py` 2 项（入库/幂等/列表置顶/分组筛选/元信息计数/详情/搜索/用户隔离/校验与 track 推断）+ `test_interview_library.py / test_interview_archives.py / test_interview_plan.py / test_interview_plan_jobs.py / test_interview_generation_cache.py` |
| 前端 Vitest / 构建 | 全量 **62 文件 / 478 passed**（新增 `interviewPlanQueue.test.tsx` 单题加入题库、全部加入时跳过已加题、刷新保留）；`npm run build` 通过 |
| 数据库与部署 | 迁移已应用，`alembic_version=a7c8d9e0f1a2`，`interview_questions` 表与索引/唯一约束存在；重建并启动 `backend / worker / interview-worker / frontend` |
| 浏览器验收（Playwright，真实后端） | 登录管理员 → 载入验收计划（仅拦截 `/plan/jobs/latest` 恢复）→ 点单题「加入题库」后按钮变「已在题库」并提示 `已加入题库新题区（NEW-...）` → 切「常规题」题库页，新题出现在「新题收藏」分组，搜索/列表可见，点开抽屉展示题干背景、评分点、追问与「新题收藏 · AI 生成」页脚；截图 `.ui-audit/plan-bank-add.png`、`.ui-audit/plan-bank-list.png`、`.ui-audit/plan-bank-detail.png`。验收临时题与事件日志已从数据库清理。 |

> 说明：本轮实现的是 `docs/interview/2026-12-17-question-bank-new-area-discussion.md` 推荐的「第一阶段」简化落地；题目编辑/下架、引用子表与旧题统一迁库留待后续。

## 二十三、超全学习版与三类内置完整版题库（2026-12-17，v7.7.0）

### 23.1 需求与定位

- 标准模式继续按面试时长估算题数（如 120 分钟约 20 题），用于限时模拟与考前训练。
- 新增「超全学习版」：不按分钟限制题数，由 LLM 根据知识覆盖情况决定总题数与分批续写节奏，面向长期学习材料。
- 内置完整版备选（v7.7.7 起为四类），均已提前生成并导入静态题库，直接可学，不必每次现场生成：
  1. 常规 Agent 开发（`full-agent-dev`，48 题 → v7.7.6 重做为 93 题）
  2. 常规 Agent FDE（`full-agent-fde`，48 题 → v7.7.6 重做为 80 题）
  3. 制造业 FDE（`full-manufacturing-fde`，48 题 → v7.7.6 重做为 86 题）
  4. 本地大模型与端侧部署（`full-local-llm`，v7.7.7 新增 36 题）
- 其他岗位不预置：用户在下方贴自定义 JD，走 `full_category=custom` 的运行时超全学习版分段生成。

### 23.2 后端分段续写机制

实现位于 `backend/app/services/interview_plan.py`：

- 模式常量：`PLAN_MODE_STANDARD = "standard"`、`PLAN_MODE_FULL = "full"`；安全护栏 `FULL_PLAN_BATCH_SIZE = 10`、`FULL_PLAN_MAX_QUESTIONS = 120`、外部通道 `FULL_PLAN_MAX_BATCHES_EXTERNAL = 12`、本地通道 `FULL_PLAN_MAX_BATCHES_LOCAL = 6`。
- 首批提示词要求模型输出整体框架 `coveragePlan`、第 1 批题目 `questions`、下一批主题 `nextTopics` 与是否结束 `done`；后续由 `_full_continuation_prompt` 携带已生成题干与 `nextTopics` 续写下一批，直到 `done=true`、没有新题且没有 `nextTopics`、达到题数上限或批数上限。
- 每批合并后执行 `_dedupe_question_stems`：按字符二元组 Jaccard 相似度 ≥ 0.78 过滤近似重复题，避免模型分批续写时换句话重出。
- 本地通道保持流式，超全版预算为 `LOCAL_PLAN_BUDGET_S * 2`；外部通道单批 `max_tokens` 约 6000–9000、超时 180s，并记录每批完成日志（本批/累计题数、nextTopics 数量、done）。
- `normalize_plan` 支持 `plan_mode / full_category`：full 模式不把题目截断到目标题数、不强行凑 timeline 时长、单段允许最长 240 分钟；返回 `planMode / fullCategory / fullCategoryLabel / fullBatchCount`，`targetQuestionCount` 等于最终题数。标准模式保持原逻辑。
- 接口 `POST /api/interview/plan/generate` 的入参加入 `plan_mode: "standard" | "full"`、`full_category`（最长 40）；任务 payload、`job_to_dict` 与历史记录同步透传 `planMode / fullCategory`。提示词版本升至 `ip-plan-2026.12.17.2`。

### 23.3 三类内置完整版题库

- 生成脚本：`backend/scripts/generate_full_banks.py`，读取根目录 `.env` 的外部模型配置，按分类并行、每类 6 个学习模块 × 8 题，共 3 × 48 = 144 题，原始结果写 `.ui-audit/full_banks_raw.json`。
- 导入脚本：`backend/scripts/import_full_banks.py`，幂等清理 `FULL-` 前缀旧题后追加，同时写前端 `frontend/src/data/interview/questions.json` 与后端 `backend/app/data/interview_questions.json`，校准 `version: 2`、`count: 572`、`groups`、`resumeGroups`。
- 题号前缀：`FULL-AD-101..608`（常规 Agent 开发）、`FULL-FDE-101..608`（常规 Agent FDE）、`FULL-MFG-101..608`（制造业 FDE）；静态题库由 428 题增至 572 题，前后端 JSON SHA256 前 12 位均为 `0bfcf2ed3833`。
- 144 题统计：题型 `system 32 / scenario 27 / concept 23 / project 17 / troubleshoot 16 / behavioral 14 / compare 10 / debug 5`；难度 `高级 72 / 中档 68 / 压轴 3 / 基础 1`；平均题干约 72.7 字、平均答案约 495 字；无空题/缺答案、ID 全唯一。
- 题库接口 `GET /api/interview/questions` 的 `limit` 上限与 `interview_library.list_question_summaries` 内部 clamp 均由 400 提升至 1200；前端题库页一次拉取 1200 题，避免 572 题被截断。

### 23.4 前端交互

- 计划页新增「出题版本」二选一：标准模拟面试 / 超全学习版；选择超全学习版后顶部预览显示「超全学习版 / 不限」，时长输入禁用，提交按钮显示「生成超全学习版（… · LLM 决定题数）」；`planMode / fullCategory` 写入本地保存状态，历史复用与资料档案载入时可恢复。
- 新增「完整版备选」卡片区（`FULL_PLAN_PRESETS`）：三类卡片均可「选此分类」或「打开内置题库」；自定义 JD 可选 `custom`，提示贴入 JD 后分段生成。
- 题库页顶部新增 `.iv-complete-strip` 完整版区域，展示三类分类卡片（题数 / 已掌握数量），点击即按 `group='complete' + resumeGroup` 筛选；来源下拉新增「完整版」；计划页点「打开内置题库」可跨页签定位到对应分类（`bankFocus` / `onOpenFullBank`）。

### 23.5 验证与发布

| 项 | 结果 |
| --- | --- |
| 后端定向回归 | `test_interview_plan_full_mode.py + test_interview_plan.py + test_interview_library.py + test_interview_generation_cache.py` **62 passed**（另曾 `full_mode + plan + library` 52 passed） |
| 前端单测 / 构建 | `interviewPlan.test.tsx` 11 passed；计划相关两文件 **25 passed**；`npm run build` 通过 |
| 真实外部模型端到端（Playwright 同款登录态脚本） | `plan_mode=full` + `full_category=custom` + `deepseek-v4.1-flash-1017`：12 批分段续写全部成功，约 144 秒返回 `status=done`，最终 **110 题**（12 批共 120 题中 10 题被近似题干去重过滤），`planMode=full / fullCategory=custom / fullCategoryLabel=自定义 JD`；首两批日志确认按 `nextTopics` 续写且 `done=false`。端到端后补了两处结果整理：`normalize_plan` 保留 `fullBatchCount`、清理标题里的「（第 1 批）」后缀，并补单测覆盖。 |
| 浏览器验收（Playwright，真实账号与后端） | 题库页完整版条 3 类各 48 题；点「常规 Agent 开发」显示 48 题并可开抽屉看详情；计划页切超全学习版后选「制造业 FDE」再点「打开内置题库」，自动跳到题库页并筛选该分类 48 题；截图 `.ui-audit/fullbank-list.png`、`fullbank-category.png`、`fullbank-detail.png`、`plan-full-mode.png`、`fullbank-mfg.png` |
| 部署 | 重建前端 `dist` 与后端镜像，重启 `backend / worker / interview-worker` |
| 产品版本 | `7.6.1 → 7.7.0`（`frontend/package.json` 与 `FALLBACK_APP_VERSION` 同步） |

### 23.6 2026-12-17 补记：外部分段避重与题干 / 追问写法优化（v7.7.1，提示词 `ip-plan-2026.12.17.3`）

- 外部分段（标准模式两段生成）：第 1 段提示词要求优先覆盖高频核心主题但为后半段预留至少 2–3 个互补主题，并在 JSON 顶层输出 `coveredTopics`（3–8 个主题短词）；第 2 段把 `coveredTopics` 与前半段题干一起注入，并加上「后半段避重约束」——不得以已覆盖主题作为主考点、不得换措辞/项目名重出，优先覆盖前半段没考到的能力维度、场景、题型和难度；若必须提到已覆盖主题，只能作为背景约束，核心考点必须落在新主题上。`coveredTopics` 不进入最终 `normalize_plan` 结果。
- 题干写法统一：所有非紧凑提示词新增「题干与追问写法」段，要求 `question` 是主问、控制在 60–80 个汉字（硬上限 90 字），只考一个核心问题；原本塞进题干的多个小问拆成 `followUps`（2–4 条、每条一个独立追问）。超全学习版首批提示词、`_full_continuation_prompt` 续写提示词同步更新；本地紧凑模式题干上限从 45 字放宽到 60 字并同样禁止多小问堆砌。
- 归一化兜底：新增 `_split_multi_question_stem`，当题干超过 80 字且含至少 2 个问号时，保留第一问为主问，后续问句自动并入 `followUps`（去重、最多 4 条）；短题干或无法安全拆分时原样保留。
- 验证：`test_interview_plan_full_mode.py + test_interview_plan.py + test_interview_library.py + test_interview_generation_cache.py` **64 passed**，覆盖外部分段避重提示词/`coveredTopics` 注入、超全续写避重规则与多问号题干拆分。

## 二十四、2026-12-17 补记：超全学习版解除 48 题隐性上限（v7.7.4，提示词 `ip-plan-2026.12.17.4`）

### 24.1 问题定位

用户反馈本地模型生成超全学习版时界面显示「已输出 24,000 字符」，最终只有 48 题，怀疑 24000 字处结果被截断。排查任务 `d21f86c3ce404bfaae27601e42c77884`（2026-12-17 14:51–14:56，耗时 279s）后确认是两个独立问题：

1. **24,000 只是进度预览缓存上限，不是结果截断**：worker 的 `on_delta` 把累计流式输出写入 `progress_text` 时只保留尾部 `INTERVIEW_JOB_PROGRESS_MAX_CHARS=24000`，前端又只展示尾部 5000 字；但标题用 `activeProgressText.length` 显示「已输出 24,000 字符」，造成“24000 字处被截断”的误解。该任务最终落库 `questions` 为 48 题、结果 JSON 约 49,304 字符，没有截断丢失。
2. **48 题是本地完整版的硬上限**：旧规则 `FULL_PLAN_MAX_BATCHES_LOCAL=6` × `compact` 下 `batch_size=8` = 48；任务日志显示 6 个批次全部 `done=false`、每批都还有 `nextTopics`，恰好在第 6 批被循环上限截停。外部通道旧规则 12×10=120，另有全局 `FULL_PLAN_MAX_QUESTIONS=120`。

### 24.2 改动

- **统一本地 / 外部批量与保护上限**（`services/interview_plan.py`）：`FULL_PLAN_BATCH_SIZE=10`（本地不再在 compact 下缩成 8）、`FULL_PLAN_MAX_BATCHES_EXTERNAL/LOCAL=16`、`FULL_PLAN_MAX_QUESTIONS=160`。160 题 / 16 批只作成本与死循环保护，何时 `done` 由 LLM 依据覆盖计划判断；接近题量上限时续写提示中的请求题数自动收紧（如只剩 1 道容量就请求约 1 道）。
- **本地完整版提示词去冲突**：旧本地 `compact_rules` 写「question 不超过 60 字、referenceAnswer 80–140 字」，与完整版 60–80 字 / 180–320 字打架；现本地完整版使用独立输出要求：题干 60–80 字（硬上限 90）、`followUps` 2–4 条、`referenceAnswer` 180–320 字，并显式禁止 JSON 字符串值内出现未转义英文双引号。首批提示要求 `coveragePlan` 列 8–15 个互不重叠的学习模块，`coveredTopics` 2–4 个，`nextTopics` 2–5 个，`done=false`。
- **续写带进度与全量避重**（`_full_continuation_prompt`）：每批带上 `coveredTopics` 已覆盖主题、`coveragePlan`（最多 16 项）、`nextTopics` 和**全部已生成题干**（原为最近 90 题）；要求顶层必须同时返回 `questions / coveredTopics / nextTopics / done`，覆盖计划未完成不得提前 `done`。模型漏写 `coveredTopics` 时用本批请求的 `nextTopics` 兜底记账；漏写 `done` 时按 false 继续，直到模型显式结束、无题无主题、题量/批数上限或时间预算。
- **单批 JSON 容错，不再丢掉前面批次**：每批最多就地重试一次；仅对 JSON 格式错误、空内容、`finish_reason=length` 截断重试，截断时把本批请求题数减半（下限 4）并在重试提示强调双引号与完整闭合。`_local_stream_text` 现在识别流末 `finish_reason=length` 并抛出明确「截断」错误，避免把截断当普通 JSON 错。
- **时间预算落地**：`FULL_PLAN_LOCAL_BUDGET_S=1500`（25 分钟）、`FULL_PLAN_EXTERNAL_BUDGET_S=900`；`_invoke_full_plan` 每批开始前检查剩余预算（低于 `FULL_PLAN_MIN_REMAINING_SECONDS=45` 即停止并保留已生成题目），各批超时按剩余预算收敛。`INTERVIEW_JOB_TIMEOUT_SECONDS` 由 1200s 调整为 1800s（30 分钟），覆盖 1500s 预算 + 检索/入库余量及单次本地调用下限。
- **分批进度进任务日志**：worker 新增 `on_event` 回调，超全学习版每批完成写 `batch` 事件（`eventLabel=分批进度`），记录本批题数、累计题数、`nextTopics` 数量、`done` 与停止原因；预算耗尽提前收尾也写事件。`merged` 内部记录 `fullStopReason`（`done / question_cap / batch_cap / no_more_topics / time_budget`）供日志排查，不进入 `normalize_plan` 结果契约。
- **前端预览与步骤文案**（`InterviewPlanTab.tsx`）：预览缓冲达 24000 字时标题改为「预览仅保留最近片段」，底部明确说明只展示最近 5000 字、服务端最多保留尾部 24000 字缓存、「不是结果截断」以及超全学习版会按批继续生成；完整版加载步骤改为「按模块分批生成超全学习版题库（题量由 LLM 根据覆盖情况决定）」，不再显示「生成约 0 道开放式题」。

### 24.3 验证结果

| 项 | 结果 |
| --- | --- |
| 后端定向回归 | `test_interview_plan_full_mode.py + test_interview_plan.py + test_interview_plan_jobs.py + test_interview_generation_cache.py + test_interview_library.py` **80 passed**（含本地流式截断识别用例） |
| 前端单测 / 类型检查 | `interviewPlanQueue.test.tsx` 15 passed（新增 24000 字符预览提示用例）；`npx tsc -b` 通过；`npm run build` 通过 |
| 真实 Strata 两批提示词验证（关闭思考） | 首批 59.9s / 5148 completion tokens：10 题、`coveragePlan` 12 模块、`coveredTopics` 4 个、`nextTopics` 4 个、`done=false`，平均题干 48.2 字、平均答案 387.7 字、10 个字段齐全，一次解析成功；续写批 63.6s / 5240 tokens：11 题、累计去重后 21 题、`coveredTopics`/`nextTopics` 各 4 个，一次解析成功（该次模型漏写 `done` 字段，代码按 false 继续，并已把「done 不能省略」补进续写提示）。 |
| 观测说明 | 若一直未显式 `done`，会由 160 题 / 16 批 / 1500s 任一保护上限收尾并在 `batch` 日志写明停止原因，不会静默卡死或丢题。 |

> 本轮仅改代码与前端构建，未新增 Alembic 迁移（`fullStopReason` 不进入结果契约，不新增表字段）。

## 二十五、2026-12-17 补记：出题路线递进、同层避重与灵活追问（v7.7.5，提示词 `ip-plan-2026.12.17.5`）

### 25.1 改动

- **共享出题顺序规则**（`services/interview_plan.py` 的 `_plan_prompt`，标准版 / 超全学习版 / 外部分段共用）：新增「出题顺序与递进逻辑」段，要求按三要素综合排序——① 考察项目/能力模块（按 JD 权重与简历真实经历，核心优先）；② 简易程度（基础概念 → 中档机制/实现 → 高级取舍/排障/架构）；③ 逻辑依赖（前置知识先考、综合应用后考）。先排路线再出题，`timeline` 顺序与路线一致，`why` 写清承接哪一题/哪一层。
- **区分「同层不重复」与「跨层加深」**：同一考察方向同一层次只出一题；若要沿同一主线继续，必须提升到更高层次（概念/原理 → 实现细节 → 权衡取舍 → 指标验证 → 失败排障 → 复盘迁移），禁止换措辞、换项目名、换案例重出。`why` 上限由 25 字放宽到 40 字，用于写清所属模块、考察点与承接关系。
- **超全学习版首批提示**：`coveragePlan` 从“模块分类清单”改为“按出题顺序排列的路线图”，每项写成「模块名（难度：基础/进阶/高级）」，整体覆盖 8–15 个模块并按依赖递进；`coveredTopics` 按本批实际出题顺序；`nextTopics` 按下一批优先顺序，第一项必须紧接本批最后一题的深度或逻辑（优先尚未覆盖路线模块或本批展开主线的下一层，不要退回已完成基础模块）。
- **超全学习版续写提示**（`_full_continuation_prompt`）：`coveragePlan`、已覆盖主题、`nextTopics` 全部改为编号顺序输出；新增「上一批停点」（上一批最后一题题干 + 本批下一题题号），要求本批第一题承接停点继续深挖或进入下一依赖模块；续写要求新增「一道一道加深挖（不是重复）」条款，明确「主考点 + 核心答题框架」相同即算重复，只有提升考察层次并写清承接关系才可继续。
- **外部标准版分段提示**（`_external_chunk_prompt`）：第 1 段增加由浅入深路线与逻辑承接，并要求前半段停在主线中段深度、给后半段留继续深挖空间；后续段增加「承接上一段（第 N-1 题 → 第 N 题）」与逐题加深规则，同时保留原有「后半段避免重复前半段主题」等避重约束。
- **灵活追问（2–6 条）**：提示词不再固定 2 条。概念题 2–3 条，项目/场景/架构题 4–6 条；每条只问一个独立追问、不超过 26 字，并按「澄清边界/原理 → 实现与取舍 → 指标/验证 → 失败/降级 → 复盘迁移」层层加深。后端新增 `MAX_FOLLOW_UPS=6`，归一化 `followUps` 与多问号题干拆分兜底上限由 4 提到 6；前端 `InterviewPlanTab.tsx` 读取计划题目时 `followUps.slice(0, 5)` 同步改为 `slice(0, 6)`。
- **本地完整版输出预算**：每批 10 题的 `max_tokens` 从 8000 提到 10000（`max(7000, min(12000, 2800 + request_batch_size * 720))`），外部完整版提到 `2200 + request_batch_size * 640`（上限 11000），给更长追问和参考答案留余量；截断重试仍沿用单批减半逻辑。
- **版本**：产品 `7.7.4 → 7.7.5`；`INTERVIEW_PLAN_PROMPT_VERSION` 升至 `ip-plan-2026.12.17.5`（旧出题缓存 key 自然失效）。

### 25.2 验证结果

| 项 | 结果 |
| --- | --- |
| 后端定向回归 | `test_interview_plan_full_mode.py + test_interview_plan.py + test_interview_plan_jobs.py + test_interview_generation_cache.py + test_interview_library.py` **81 passed**；`python -m compileall -q app` 通过 |
| 前端单测 / 构建 | `interviewPlanQueue.test.tsx + interviewPlan.test.tsx + assistantPageContext.test.ts` **38 passed**；`npm run build`（p2m@7.7.5）通过 |
| 真实 Strata 首批（最终版提示词，关闭思考） | 10 题 / 5663 completion tokens / 223.9s（该时段本机推理偏慢；前一次同类运行 63.0s / 5314 tokens）；`coveragePlan` 15 个带难度模块，`nextTopics` 4 个带承接说明；`followUps` 数量 `[3,4,4,4,4,3,4,4,4,4]`（平均 3.8），`why` 平均 36.1 字，题干平均 49.3 字，`done=false`，一次解析成功 |
| 真实 Strata 续写（最终版续写提示） | 首轮成功：74.6s / 4181 tokens / `finish_reason=stop`；10 题全部为高级场景/方案/复盘题，第 1 题接停点第 10 题（评测体系 bad case → 线上排障根因定位），`followUps` 全部 4 条，`nextTopics` 给出行为面 + Agent 循环/工具调用/评测进阶层；与首批合并去重后 20 题无重复题 |
| 一次探测失败与兜底 | 裸 HTTP 探针（不经过生产重试）曾出现一次续写 JSON 不完整解析失败；正式 `_invoke_full_plan` 会识别 `finish_reason=length` 并有「本批请求题数减半（下限 4）重试一次」保护；随后将本地完整版单批 `max_tokens` 提到 10000 并复测续写首轮成功 |
| 部署与版本 | 重建 `backend / worker / interview-worker` 镜像并重启；`/health` 返回 `7.7.5`，前端标题 `P2 7.7.5 Media · 灵境工作台`，容器内 `MAX_FOLLOW_UPS=6`、提示词 `ip-plan-2026.12.17.5` |

## 二十六、2026-12-17 补记：三类完整版学习题库重做与去重（v7.7.6）

### 26.1 背景

- 旧版三套内置完整版题库为「每类 6 个模块 × 每模块 8 题 = 48 题」，三类题量完全一样且存在跨模块语义重复（例如 FDE 的单向同步边界、P5 租户隔离、试点推广重复，制造业的边缘/中心算力分工、SOP 版本控制、知识冲突、客诉追溯重复）。用户要求重出三套题，不再统一 48 道。
- 继续固定使用 DeepSeek V4.1 Flash（`deepseek-v4.1-flash-1017`，`thinking=disabled`），不启用 Pro；静态题库一次性生成导入，不依赖运行时现场调用模型。

### 26.2 新出题路线与题量

- 三套各自按「模块 → 难度（基础→中档→高级→压轴）→ 逻辑依赖」排学习路线，题量不同：
  - 常规 Agent 开发：93 题，8 个模块（Agent 基础与 Prompt 上下文 10 / RAG 与知识工程 14 / Agent 架构与工具系统 14 / 后端底座与工程化 12 / 评测、可观测性与发布 12 / 安全、合规与失败治理 8 / 项目深挖与真实取舍 15 / 综合场景、排障与行为面 8）。
  - 常规 Agent FDE：80 题，7 个模块（需求发现与干系人 10 / 方案设计、PoC 与成本 12 / 交付物、部署与集成 12 / 现场排障与稳定性 12 / 安全、合规与私有化 10 / 采用率、变更管理与 ROI 10 / 项目深挖与综合案例 14）。
  - 制造业 FDE：86 题，7 个模块（制造业业务域与系统版图 12 / 现场数据、工业协议与边缘 12 / 工业 AI 与 Agent 场景 16 / 制造业 RAG 与知识工程 12 / 部署、安全与运维 10 / 项目交付、试点推广与 ROI 12 / P12M 与项目深挖综合案例 12）。
- `generate_full_banks.py` 重写：每批 6 题，携带当前模块/已覆盖考点/全类别已有题干与避重规则；题干 60–80 字（硬上限 90）、单主问、追问 2–6 条按「澄清边界/原理 → 实现与取舍 → 指标/验证 → 失败/降级 → 复盘迁移」加深，答案 320–560 字并给面试口径；自动读取 `planDefaults.ts` 最新简历（P12/P12M/P2 三路召回、P5 pg_trgm 等口径），项目深挖只引用真实经历。
- 生成容错：`_extract_json_object` 去围栏/尾随逗号/裸换行，新增 `_repair_inner_quotes` 修复答案中未转义英文双引号；JSON 截断或解析失败时自动本批减半重试；断点写入 `.ui-audit/full_banks_progress.json`，支持 `--probe / --fresh / --category`。

### 26.3 去重与导入

- 全量审出并定点替换 23 道语义/近似重复题（AD 13 / FDE 3 / MFG 7）：如 P02 断点续跑两题合并保留项目深挖题、通用状态机改为并行工具调用；P12 对象存储重复改为多 Agent 交叉评审；P2 三路召回重复改为多端会话与配置隔离；FDE 单向同步集成题改为 ERP 窄窗限流对账、P5 租户隔离改为身份委托；制造业 SOP 版本/客诉追溯/物料齐套/边缘中心算力/SOP冲突/权限审计等重复均换为独立考点（上料防错、8D 报告、换线防呆、模型静默降级巡检、共享终端、排产插单复盘等）。替换后再次按字符二元组审计，无 ≥0.45 近似题。
- `import_full_banks.py` 重写：校验 `FULL-` 前缀、ID 唯一、分类非空、同分类无完全重复题干；幂等删除旧 `FULL-` 题后追加新题，保留 428 道基础题，同步写前后端两份 `questions.json`，并生成 `frontend/src/data/interview/bankCounts.ts` 供计划页/题库页动态读取题量。
- 最终 259 题数据校验：ID 唯一、同分类无重复题干；每题追问 4–6 条（均包含 2–6 区间）、rubric ≥4、口述版与答案完整；常规 Agent 开发题干均长 63.0 字、答案均长 526.3 字；常规 Agent FDE 51.8 / 483.9；制造业 FDE 57.0 / 482.9。全部题干硬上限 ≤90 字。
- 新题号：`FULL-AD-1001..1093`、`FULL-FDE-1001..1080`、`FULL-MFG-1001..1086`；静态题库总量 428 + 259 = **687 题**。

### 26.4 前端与发布

- `InterviewPlanTab.tsx` 三张完整版预设卡片改用 `FULL_BANK_COUNTS` 动态题量，打开题库提示语同步动态化；`QuestionBankTab.tsx` 完整版说明动态汇总三类题量。
- 版本：产品 `7.7.5 → 7.7.6`；运行时出题提示词未改，`INTERVIEW_PLAN_PROMPT_VERSION` 保持 `ip-plan-2026.12.17.5`。
- 验证：`backend/tests/test_interview_library.py` 18 passed（新增三类完整版题量、模块数、追问范围、无重复题干断言）；前端 `interviewPlan.test.tsx` 11 passed、`npm run build` 通过；重建 `backend / worker / interview-worker` 镜像并验证 `/health`、`/api/interview/questions` 题量与页面展示。

## 二十七、v7.7.7：新增「本地大模型与端侧部署」完整学习题库

### 27.1 需求与定位

- 结合用户近期本地 LLM / 端侧模型实践，新增第四套内置完整版学习题库 **本地大模型与端侧部署**（`full-local-llm`），用于理解本地大模型原理、任务选型、硬件生态与 FDE 私有化交付，不把题库做成显卡型号参数背诵。
- 题量定为 **36 题 / 7 个模块**（`FULL-LLM-1001..1036`），不再套用 48 题配额；四套完整版共 295 题，静态题库总量 428 + 295 = **723 题**。
- 第一题改为开放题：「你接触过哪些常用的开源大模型？它们分别适合怎么用、大致需要什么硬件？」从模型谱系、用途和硬件门槛展开，后续题按「模型 → 量化 → 推理 → RAG/端侧 → 硬件 → 微调 → FDE 交付」递进。
- 硬件题考容量、带宽、CUDA/ROCm 生态、统一内存、微调工具链与交付取舍，不考具体显卡 SKU 的参数；覆盖 NVIDIA 微调工具链与 DGX Spark 统一内存盒子的概念、适用边界和数据中心吞吐差异。

### 27.2 模块与内容

| 模块 | 题量 | 覆盖点 |
| --- | ---: | --- |
| 01 开源模型全景与任务选型 | 6 | 常用开源模型谱系、用途与硬件门槛、Dense/MoE、Base/Instruct/Reasoning、模型卡与许可、本地运行工具 |
| 02 量化、显存与内存分层 | 6 | 权重显存估算、GGUF/AWQ/GPTQ、Q/IQ 后缀、MoE 显存/内存/SSD 分层、KV 缓存、top-1/KL 与业务评测、量化回归与安全对齐 |
| 03 本地推理性能与服务化 | 6 | prefill/decode、TTFT/TPOT、prefix cache、batching、容量压测与 SLO、OpenAI 兼容网关、鉴权审计与降级 |
| 04 本地 RAG 与端侧小模型 | 5 | embedding/reranker 分工、检索评测、0.5–4B 与 8–15B 选型、结构化抽取与确定性校验、端云混合 |
| 05 硬件生态与部署栈 | 5 | CUDA 与微调生态、DGX Spark 边界、显存与统一内存、多卡扩展、AMD/CPU/NPU、容器化与离线交付 |
| 06 微调、安全与评测 | 4 | RAG/微调/Prompt/换模型判断、LoRA/QLoRA、NVIDIA 微调与 MoE 注意、本地安全合规与黄金集验收 |
| 07 FDE 全链路交付与场景 | 4 | 窄场景 PoC 与价值证明、全链路职责与 IT 交接、老板/客户沟通、现场故障降级与复盘 |

### 27.3 生成、去重与接入

- `generate_full_banks.py` 的 `CATEGORIES` 新增 `full-local-llm`，支持分类级 `extraRules`（首题开放、不考 SKU 参数、覆盖 NVIDIA/Spark/微调认知）；模块 03 考点同步为 prefix cache 与容量压测/SLO。
- 生成后审计发现 1014（offload）与 1010/1026 语义重叠、1016（KV 容量规划）与 1011 重叠，定点替换为 **Prefix cache 复用与多租户隔离** 和 **容量压测与 SLO 验收**；同时修正模型输出的 `OpenI/decod/GQTQ` 拼写、收紧过长答案与重复追问。最终 36 题：题干均长 56.1 字（硬上限 ≤90）、答案均长 493.4 字、追问 4–5 条、rubric ≥4；按字符二元组审计无近似重复。
- `import_full_banks.py` 新增 `full-local-llm → 本地大模型与端侧部署`，幂等导入并同步前后端题库 JSON 与 `bankCounts.ts`（`full-local-llm: 36`）。
- `interview_plan.py` 的 `FULL_PLAN_CATEGORY_LABELS` 新增 `local-llm`，`normalize_full_category` 支持 `full-local-llm / local-llm / 本地大模型 / 本地大模型与端侧部署 / 端侧部署` 别名。
- 计划页 `FULL_PLAN_PRESETS` 新增第四张卡片「本地大模型与端侧部署」，题库页完整版区域与说明改为四类动态汇总，自定义 JD 文案改为「其他岗位」。
- 版本：`7.7.6 → 7.7.7`；运行时出题提示词未改，`INTERVIEW_PLAN_PROMPT_VERSION` 保持 `ip-plan-2026.12.17.5`。

### 27.4 验证

- 后端定向回归 `test_interview_library.py + test_interview_plan_full_mode.py + test_interview_plan.py + test_interview_generation_cache.py`：**73 passed**；新增断言覆盖四类题量、新分类首题开放、NVIDIA/Spark/微调覆盖与题干不含指定 SKU 参数。
- 前端 `interviewPlan.test.tsx` 11 passed；`npm run build` 通过；重建 `backend / worker / interview-worker` 容器并核对 `/health` 返回 `7.7.7`、题库接口总数 723 与四类完整版题量。
