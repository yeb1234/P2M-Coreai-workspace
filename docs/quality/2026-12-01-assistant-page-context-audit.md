# P2 灵境小助手页面上下文审计（2026-12-01）

> 状态：历史参考（2026-12-01 审计时点）

审计对象：`http://127.0.0.1:12302`（Media 完整版）与 `http://127.0.0.1:12315`（Lite）。
重点范围：面试 Agent 五个标签（题库 / 项目特训 / 模拟面试 / 三本书 / 知识库）及页面内细节功能。

## 结论

主链路「页面状态 → 助手上下文 → 意图识别 → 工具挂载」已可用。本轮又修掉三个会造成「页面里有、助手说没有」的缺口：

1. **项目特训分组与题量没有进入上下文**：助手只能看到「当前标签：项目题库」，无法回答几组、每组几题。
2. **标签名称与页面不一致**：页面叫「项目特训」，上下文却写「项目题库」。
3. **低相关视频卡片可能和正文自相矛盾**：正文说没有，下面仍挂 0.03 分课程；本轮已完成阈值过滤并用“量子纠缠”这类低相关查询复测。

另完成商汤 API Key 的真实可用性测试（只测试，未切换生产）。

## 本轮修复

### 1. 项目特训分组上下文

- `frontend/src/stores/interviewContextStore.ts`
  - 新增 `InterviewProjectGroup` 和 `projectGroups` 状态。
- `frontend/src/components/interview/QuestionBankTab.tsx`
  - 项目模式题库加载完成后，把「简历组 → 题量 / 已掌握数」写入全局上下文；离开项目标签时清空。
- `frontend/src/lib/assistantPageContext.ts`
  - `项目特训` 标签下注入：`项目题分组（共 33 题）：核心 Agent & LLM 工程组 10 题...`
  - 标签名从「项目题库」改为「项目特训」，与页面导航一致。
- `frontend/src/hooks/useAssistantPageContext.ts`
  - 增加 `projectGroups` 依赖，分组数据变化时重算上下文。

实测：项目特训页提问「当前面试页是什么标签？这个标签下有几组题？每组大概几道？」  
回答：「当前面试页标签是 项目特训。这个标签下共 33 道题，分为 5 组……」，并逐组给出 10/6/6/1/10 题与已掌握数。

### 2. 知识库检索意图

- `configs/prompts/clientPrompts.ts`
  - 面试意图补充：`知识库|知识文章|专题文章|查知识|检索知识|原理|版本演进|版本差异|演进路线|设计取舍`。

实测：在书库页问「ReAct 和 Plan-and-Execute 的区别是什么？查一下知识库再答。」  
前端显示「调用了 2 次工具」，后端日志确认两次 `search_interview_knowledge`；回答先说明知识库没有完全对口的专题文章，再结合 B-1-1 评分点作答。

### 3. 低相关视频卡片过滤

- `backend/app/agents/chat_agent.py`
  - `_MIN_VIDEO_REFERENCE_SCORE = 0.2`
  - `_video_relevance()` 取 vector / lexical / meta / rerank 最大值。
  - traced 分支过滤低分命中；正文点名的命中保留。
  - 无 traced 分支不再回退到低分 `hits[:3]`。

实测：面试页问「量子纠缠和贝尔不等式有相关视频吗？」  
回答「没有找到相关片段，不拿无关课程凑数」，页面**没有出现任何视频卡片**，工具调用 1 次。

### 4. 原书页码 / 原文上下文

- `BookReaderTab` 写入 `bookLocation`（书 ID、页码、总页数、标题、当前页原文）。
- `buildInterviewContext()` 在有题、无题两个分支都带当前书页与原文开头。
- `useAssistantPageContext` 增加 `bookLocation.text/title` 依赖，异步加载原文后能刷新上下文。

实测：书 B 第 6 页 / 共 304 页，问「当前第几页？这一页在讲什么？」  
回答「《AI Agent 应用开发宝典》（书B），第 6 页，共 304 页」，并概括「第 01 章 Agent 循环与编排、四类边界、B-1-1 压轴题评分点」。

### 5. 其他页面名兜底

- `assistantPageContext.ts` 新增 `VIEW_LABELS`，覆盖全部 `ActiveView`；没有专属结构化内容的页面至少返回页面名和「不要猜测具体数据」。
- `buildVideoContext(null)` 返回「当前页面：IT 视频站；当前没有打开具体视频」。

实测：
- 工作台：「当前页面是 工作台」，并说明只能看到页面名，不能读学习统计/推荐列表。
- 视频站无视频：「当前页面是 IT 视频站」「当前没有打开任何具体视频」。
- 待办页：识别筛选条件、今日到期 0/0、进行中 0、已逾期 0。
- 便签页：识别「便签 页」，列出 3 条最近便签。

## 逐页验收矩阵

| 页面 / 标签 | 页面上下文 | 工具 / 意图 | 结果 |
|---|---|---|---|
| 题库 · B-1-1 | 题号、题干、评分点 | 讲题、同类题、知识库 | 通过 |
| 题库 · 去书里看 | 保留完整题目对象 | 切换到书库后仍能识别题目 | 通过 |
| 项目特训 | 33 题 / 5 组 / 已掌握数 | 分组统计 | 本轮修复后通过 |
| 模拟面试 | 当前题 C-067、题型、难度、评分点 | 按评分点追问 | 通过 |
| 三本书 · 原书 B | 书 B p.6 / 304、当前页原文 | 页意概括 | 通过 |
| 知识库 | 当前文章 ID、标题、分类、摘要、正文、关联题 | 知识库检索 | 通过 |
| 知识库 · P5 对标 | 抽屉可打开，81 复杂度分 | 静态展示 | 通过（八维明细未逐项展开） |
| 工作台 | 页面名 + 无结构化提示 | 不猜测数据 | 通过 |
| 待办 | 筛选、今日到期、进行中、逾期 | 页面问答 | 通过 |
| 便签 | 3 条便签标题与内容 | 页面问答 | 通过 |
| 视频站 · 无视频 | 页面名 + 无具体视频 | 不猜测标题/字幕 | 通过 |
| 笔记 / 日历 / 周历 / 番茄钟 / 时间中心 | 源码已接入 builder | 仅源码核对，未逐页浏览器提问 | 待补 |

## 商汤 API Key 可用性测试

- Base URL：`https://token.sensenova.cn/v1`
- 通过 P2 的 `build_chat_model('external')` 真实调用（临时 monkeypatch 配置，不改生产）：
  - 工具调用：`bind_tools([add])` 返回标准 `tool_calls`，参数 `{"a":2,"b":3}`。
  - 工具结果回灌：追加 `ToolMessage(content="5")` 后回答「计算结果是 **5**」。
  - 思考关闭：`reasoning=None`，`output_token_details.reasoning=0`。
  - 流式：`stream("只回复两个字：可用")` 返回「可用」。
- 已修改 `backend/app/services/llm.py`：`sensenova.cn` 与 `api.deepseek.com` 在 `thinking=false` 时同样注入 `thinking: disabled` + `reasoning_effort: none`。
- 未切换生产：当前仍为 `https://api.deepseek.com` / `deepseek-flash` / `thinking=false` / `external_only`。
- 注意：`deepseek-flash` 在商汤通道曾返回 429 `RateLimitExceeded.EndpointRPMExceeded`，是限流，不代表模型不可用；测试优先用 `sensenova-6.8-flash-lite`。

## 构建与部署

- 主站前端：`npm run build` 通过；最新入口 `assets/index-CfuBINvQ.js`，面试页 `assets/InterviewPage-CfwesFZ6.js`。
- 前端单测：`npm test -- --run`，55 个测试文件 / 428 个用例全部通过。
- 主站后端：`p2-siteyeb-backend:3.0`，容器 healthy，包含 `chat_agent.py` 与 `llm.py` 修改。
- Lite：
  - 重新构建 `p2-siteyeb-lite-frontend:7.2` 并用 `infra/lite/.env` 启动。
  - `12315/`、`12315/login` 返回 200；`12715/health` 返回 `status: ok`。
  - Lite 登录态未复用（不同端口未登录），未完成 Lite 内助手对话验收。

## 未决 / 风险

1. 题目详情抽屉宽 `min(980px, 94vw)`，会覆盖右侧助手输入框；直接输入会 `BU_TARGET_OBSCURED`。当前可用路径是抽屉里的「助手讲这题」。
2. `resolve_config` 的 `thinking` 来自环境变量 `EXTERNAL_LLM_THINKING`，不在数据库 runtime settings；设置页切商汤但环境变量仍为 true 时不会关闭思考。
3. 本地 embedding 服务 `host.docker.internal:1234` 未运行，检索降级为纯词法；会影响视频语义召回质量。
4. 低相关视频过滤已用「量子纠缠」复测通过，但 embedding 恢复后仍需再测一次分数分布。
5. 快速重建后浏览器可能持旧 `index.html`，动态 import 会 404；验收必须用新 query 参数或硬刷新。

## v7.6.0 增补（2026-12-16）：面试助手读屏与知识库

- **生成结果上下文**：`interviewContextStore.planContext` 保存 AI 计划页当前生成的题目清单（题号/题型/难度/题干/why/assess/followUps/referenceAnswer/answerOutline/bankQuestionId）；`InterviewPlanTab` 在 `plan` 变化时发布并清理，`useAssistantPageContext` 订阅；`assistantPageContext` 输出 `[当前生成计划题目清单]`，规则禁止回答“当前页面没打开具体题目”。
- **上下文预算**：前端 `MAX_CONTEXT_CHARS` 9000→12000；后端面试页上下文截断 2200→12000（其他页面仍 2200）。20 题计划约 6–7k 字可整份带入。
- **意图**：前端新增「第N题 / 第N道题 / 第N个题」识别；后端面试页对 None/chat/knowledge-qa/question-answer 兜底为 `interview-question`，写动作意图不抢占。
- **知识库工具**：`get_project_status`（23 个项目档案，真实证据与不能吹的边界）、`search_my_interview_archives`（按登录用户检索已保存的题库/JD/简历）；`interview-coach` / `lite-interview-coach` 升 1.2.0，单轮工具预算 6。
- **验收**：2026-12-16 Playwright 实测 AI 计划页问「第二题咋回事」返回当前计划第 2 题（X-MINE-09），面试页问 P12 状态调用 1 次工具并给出真实状态与边界；详见 `docs/interview/2026-12-16-interview-plan-ai.md` 第十五节。
