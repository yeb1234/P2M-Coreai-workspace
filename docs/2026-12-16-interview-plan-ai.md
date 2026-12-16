# P2 面试 Agent：AI 模拟面试计划功能交付报告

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
- 口径说明：以 147 线上 2026-12-15 版本作为项目事实源；P12 标注为本地开发版本、未部署公网，P12M 按交互原型与集成边界讲，不写成已上线产线。
