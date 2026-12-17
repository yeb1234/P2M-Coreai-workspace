# 面试 Agent 题库改版：常规题 / 我的项目追问 / 手撕代码

> 状态：部分现行（2026-12-16 第一轮拆分的留档；当天后续又并入博客 32 题与 6 道 P12 项目追问，当前题库 428 题，以文末「后续变化」与 `questions.json` 为准）

- 日期：2026-12-16
- 页面：`http://127.0.0.1:12302/#/interview`
- 题库真源：`frontend/src/data/interview/questions.json`
- 后端副本：`backend/app/data/interview_questions.json`（Dockerfile 构建时也会从真源覆盖）

## 1. 这次改了什么

原来的题库只有「题库 / 项目特训 / 模拟面试 / 三本书 / 知识库」五个平级入口，项目题按能力组混排，手撕题只藏在题型筛选里。这次按面试实际提问方式拆成三条线：

| 线 | 入口 | 题目数 | 用途 |
| --- | --- | ---: | --- |
| 常规题 | 「常规题」主 Tab | 262 | 八股、概念、对比、排障、系统设计、行为面试 |
| 我的项目追问 | 「我的项目追问」主 Tab | 50 | 只问本机真实项目：实现细节、失败路径、数据证据 |
| 手撕代码 | 导航右侧次级按钮「手撕代码」 | 78 | 低频，单独练；默认不进入随机开考和套卷 |

总数 390 道，知识库仍为 12 篇。

![我的项目追问](../assets/interview-project.png)

## 2. 分类规则

### 2.1 三个 track

题库每道题新增两个字段：

- `track`：`general` / `project` / `handwrite`
- `projectId`：只有项目题有值，用 `P1`、`P4`、`ZB02` 这类项目号归组

旧数据没有 `track` 时，后端和前端都按题型兜底推断：

- `type === 'project'` → `project`
- `type === 'code' | 'handwrite'` → `handwrite`
- 其他 → `general`

这样即使题库文件暂时没刷新，页面也不会把项目题或手撕题混进常规题。

### 2.2 通用底座题退回常规题

原先 `X-PROJ-11 ~ 21`、`X-PROJ-23` 这 12 道题虽然来源标着「项目」，但内容其实是通用系统设计（多租户、缓存、队列、权限等），并不对应某一个真实项目。这次统一改成：

- `track = general`
- `type = system`（`X-PROJ-23` 为 `scenario`）
- `source = 补充`
- 清空 `projectId`

项目追问里只保留能落到具体仓库、具体接口、具体取舍的题。

### 2.3 项目归组

项目题按 `projectId` 归到 17 个项目：

| 项目 | 题数 | 项目 | 题数 |
| --- | ---: | --- | ---: |
| P1 SlimTrack | 4 | P1D SlimTrack | 1 |
| P2 Yeb 视频站 | 5 | P3 产品对比 | 4 |
| P4 电商 Agent | 5 | P5 企业知识库 | 6 |
| P6 视频管线 | 2 | P7 Agent Harness | 3 |
| P7E Harness | 1 | P8 抽卡系统 | 1 |
| P8D 设计打样台 | 2 | P10 项目管理台 | 4 |
| P11 Forge | 2 | P12M 制造业方案 | 2 |
| ZB01 Agent Copilot | 3 | ZB02 DeepResearch | 4 |
| ZB03 HR Assistant | 1 | | |

P6、P8、ZB03 在本机没有找到独立源码目录，保留原有题目，没有根据想象补实现细节。

## 3. 新增的项目追问

本轮按本机仓库的 README / ARCHITECTURE / 实际代码路径补了 29 道题，重点不是「介绍一下项目」，而是「为什么这么做、崩了怎么办、数据怎么证明」。

### P1 SlimTrack

- `tenant_id` 能不能直接信 JWT；RLS 的 `SET LOCAL` 执行点在哪
- 报告任务 2+32 有界队列怎么防打爆，Redis 挂了降级后失去什么
- L1 + Redis L2 与 singleflight 怎么配合，缓存击穿和降级边界

### P2 Yeb 视频站

- 本地 Strata 与外网 DeepSeek 双通道怎么路由，超时为什么必须隔离
- 7.2 主站/转写为什么拆、Lite 保留什么砍掉什么

### P3 产品对比

- 13 列固定 schema 怎么防「抓到什么写什么」，缺失和冲突怎么分开处理
- 9 个 MCP 只读工具为什么不下放写操作
- SQLite 缓存命中后，人工改 cell 怎么不把缓存写脏

### P4 电商 Agent

- 23 个业务工具（19 读 / 4 写）怎么按域收口，售后拿不到售前写工具
- SSE 的 token / meta / error / done 四类帧怎么设计，确认卡为什么由结构化 action 驱动

### P5 企业知识库

- 8MiB 分片、MinIO 合并、SHA256 校验、断点续传与秒传怎么串
- 轻/重 Celery 队列 + 页级 chord + 幂等键怎么防重复解析
- 租户/部门树/RBAC/ACL 四层权限为什么收敛到 `decide()`
- `NOT_COMPARABLE` 与 context precision 0.18 能证明什么、不能证明什么

### P10 项目管理台

- 清单工时与人工覆盖双口径为什么不合并
- AI 排期为什么只让模型出顺序/依赖，日期交给确定性调度器
- 11 个 MCP 工具里为什么加只读代码工具，路径和角色怎么收

### ZB01 Agent Copilot

- Milvus 粗召回 + rerank + LLM 精选三层，F1 0.99 的测试口径
- Prompt → 解析重试 → Pydantic 动态模型三层参数防线
- L1 执行 / L2 安全 / L3 Judge 三层评估，Judge 为什么要独立模型族

### ZB02 DeepResearch

- 计划不确认就不检索，返工成本怎么算
- LangGraph checkpoint + PostgreSQL steps + Redis Streams 怎么断点续跑
- 90 秒 / 5 分钟两个停滞阈值分别解决什么问题

### P7 / P8D / P11 / P12M

- P7：ProjectSpec + golden.yaml + adapter 三样资产各管什么，simulated adapter 能不能进门禁
- P8D：TPM 桶预扣再回填、429 清桶冷却、FIFO 全局槽位
- P11：Artifact Registry 内容寻址与版本链，16 阶段 + G0–G5 门禁卡什么
- P12M：为什么「Agent 主链路 + 工厂确定性底座」，mock 里哪些能讲、哪些不能讲

## 4. 页面与交互

### 4.1 主 Tab

- 「常规题」：默认入口，只显示 `track=general`
- 「我的项目追问」：按项目卡片筛选，顶部不再显示能力组筛选，避免两套分组打架
- 「模拟面试」「三本书」「知识库」保持原位

### 4.2 手撕代码

手撕题放在导航最右侧，样式比其他 Tab 弱一档（虚线底边、灰色、字号略小），并标注「低频 · 最后过」。进入后顶部有一条说明：

> 手撕题优先级已调低。现在面试更常问项目追问、排障和系统设计。这组题单独放，建议最后过：重点讲思路、边界和复杂度，不必背完整实现。

![手撕代码](../assets/interview-handwrite.png)

### 4.3 模拟面试与套卷降权

- 模拟面试默认池改为「全部（不含手撕）」
- 新增「常规题」「我的项目」「手撕 · 低频」三个 scope
- 首屏默认抽题排除手撕题
- 组卷的类别槽位只从常规题里取；常规题不够时才让手撕题兜底，不会把套卷直接抽空

## 5. 后端接口

`/api/interview/questions` 新增两个查询参数：

- `track=general|project|handwrite`
- `project=P1|P4|ZB02...`（和 `track=project` 一起用）

`/api/interview/questions/random` 同样支持 `track` / `project`，随机开考可以按当前 Tab 收窄。

`/api/interview/library` 新增：

- `trackCounts`：三条线各自题数
- `projectCounts`：每个项目的项目题数

列表摘要新增 `track` / `projectId` 字段；参考答案、rubric、追问仍然只在详情接口返回。

## 6. 验证

### 6.1 构建与单测

- 前端 `npm run build`：通过（`tsc -b && vite build`）
- 前端 `npm test`：431 项通过（首次跑出一个组卷兜底用例失败，已改为「常规题优先、手撕兜底」后复跑通过）
- 后端 `pytest tests/test_interview_library.py`：12 项通过
- 新增后端断言：`track` 过滤、`project` 过滤、随机题按 track/project 收窄、meta 的 trackCounts/projectCounts

### 6.2 真实接口

登录后读取运行中的后端：

- `count = 390`
- `trackCounts = { general: 262, project: 50, handwrite: 78 }`
- `P1` 项目题 `total = 4`
- `general` 列表 `total = 262`
- `handwrite` 列表 `total = 78`

### 6.3 浏览器

桌面 1440×1100 与手机 390×844 各跑一遍：

- 三条线入口都存在，手撕按钮在桌面右侧可见
- 项目 Tab 能按 P1 筛选出 4 道题
- 手撕页显示降权说明，首屏 60 道卡片
- 打开题目抽屉，评分点、追问、参考折叠都正常
- 手机端无横向溢出
- 模拟面试 scope 能看到「全部（不含手撕）」「常规题」「我的项目」「手撕 · 低频」

![手机端项目追问](../assets/interview-mobile.png)

浏览器控制台仍有若干 `404`，落在 `/api/user-data/p2m-notes-storage`、`p2m-plugin-storage` 等用户数据 key 上，属于这些 key 尚未首次写入时的正常读取未命中，与本次题库改动无关。

## 7. 文件清单

- `frontend/src/data/interview/questions.json`：390 题，新增 `track` / `projectId`，新增 29 道项目追问，12 道通用题退回常规题
- `frontend/src/data/interview/types.ts`：新增 `InterviewTrack`、`track`、`projectId`、`trackCounts`、`projectCounts`
- `frontend/src/data/interview/projectProfiles.ts`：新增 P11 / P12M 档案，修正 P10 档案，项目档案改用 `projectId` 解析
- `frontend/src/components/interview/InterviewPage.tsx`：三入口、手撕次级按钮、随机开考按 Tab 收窄
- `frontend/src/components/interview/QuestionBankTab.tsx`：按 track 过滤、项目卡片、手撕说明
- `frontend/src/components/interview/InterviewPage.css`：项目卡片布局、手撕弱化样式、手撕说明条
- `frontend/src/components/interview/MockInterviewTab.tsx`：默认排除手撕、新增 scope、默认抽题降权
- `frontend/src/lib/interviewRound.ts`：组卷只取常规题，手撕仅在不够时兜底
- `frontend/src/lib/interviewApi.ts`：`track` / `project` 参数
- `backend/app/services/interview_library.py`：track 归类、列表/随机过滤、meta 计数
- `backend/app/routers/interview.py`：列表与随机接口参数
- `backend/tests/test_interview_library.py`：题库总数与 track/project 回归
- `docs/assets/interview-project.png`、`interview-handwrite.png`、`interview-mobile.png`：验收截图

## 8. 边界与后续

- P6、P8、ZB03 没有本机源码，现有题没有按实现细节重写；有源码后再补，不凭印象编。
- P12M 是 mock/方案演示，题目已明确写「不是上线产线」，面试时不要包装成真实客户项目。
- P9、FOUNDATION 的旧题保留，但不再作为项目追问主入口；通用底座内容已经回到常规题。
- 题库真源仍是 JSON。以后加题只需要补 `track` 和 `projectId`，后端镜像构建会自动从 `frontend/src/data/interview/questions.json` 覆盖副本，不需要手动同步两份。

## 9. 后续变化（2026-12-16 晚）

- 并入技术博客精选内容（提交 `188bb39`）：390 → **422 题**（general 294 / project 50 / handwrite 78），来源见 `docs/interview/2026-12-16-interview-bank-blog-update.md`。
- 补强项目追问（提交 `04d6b5e`）：新增 `X-DISK-P12-01`～`06` 六道 P12 项目追问，422 → **428 题**；当前分布 **general 294 / project 56 / handwrite 78**，项目归组 **18 个**（P12 6 题）；前后端 JSON SHA256 前 12 位一致为 `e4396203b49a`。
- 当前测试基线：后端全量 **180 passed，2 skipped**；前端 **59 文件 / 451 用例通过**；`npm run build` 通过。接口当前 `count=428`、`trackCounts={general:294, project:56, handwrite:78}`。
- 本文件第 1～8 节的 390 题数字、题数分布与测试数字均保留为第一轮拆分时点快照。