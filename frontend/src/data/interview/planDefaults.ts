/** 面试计划页内置样例：默认 10–20K Agent 开发 JD + 候选人真实项目经历，均可编辑。 */

export const DEFAULT_PLAN_COMPANY = '某 AI 应用公司（深圳）';
export const DEFAULT_PLAN_ROLE = 'AI Agent 开发工程师';
export const DEFAULT_PLAN_SALARY = '10-20K';

export const DEFAULT_AGENT_JD = `# AI Agent 开发工程师（10–20K）

**薪资范围**：10–20K/月　**经验**：1–3 年　**学历**：本科及以上　**地点**：深圳

## 岗位职责
1. 负责 AI Agent 应用的后端与工具链开发，落地任务规划、工具调用、记忆与多轮对话链路。
2. 基于 RAG / 知识库构建企业知识问答与业务辅助能力，负责文档解析、切分、检索、重排与引用溯源。
3. 使用 LangGraph / ReAct 等框架编排工作流，接入 MCP 工具与内部业务系统 API，处理权限、幂等与失败重试。
4. 负责 Agent 的评测与可观测性建设：Prompt 版本、离线评测集、线上日志、Token/延迟/成本监控。
5. 与产品、业务方协作拆解场景需求，把 Demo 推进到可稳定运行的工程化交付。

## 任职要求
1. 熟练使用 Python，熟悉 FastAPI 等 Web 框架，能写清晰的分层代码与异步接口。
2. 理解 LLM 应用基础：Prompt 设计、Function Calling / Tool Use、RAG 检索链路、上下文窗口与 Token 控制。
3. 熟悉至少一种 Agent 编排框架（LangChain / LangGraph / AutoGen / Dify 等），理解 ReAct、状态机与人工确认（HITL）。
4. 熟悉 PostgreSQL、Redis，了解向量检索（pgvector 或向量数据库）与常见索引/检索策略。
5. 熟悉 Docker、Linux 基础运维，能独立排查接口超时、连接池、任务队列与第三方 API 限流问题。
6. 有良好的问题拆解与表达能力，能把技术方案和取舍讲清楚。

## 加分项
- 有 MCP（Model Context Protocol）工具接入与权限治理实践。
- 有本地模型（Ollama / LM Studio / vLLM）或双通道 LLM 兜底经验。
- 有任务队列（Celery / RQ）、可观测性（Langfuse）或制造业/电商/客服行业 Agent 落地经验。
- 有个人开源项目、技术博客或可演示的 AI 应用作品。`;

export const DEFAULT_CANDIDATE_RESUME = `# 个人简历（简版，可替换为你自己的简历）

## 基本信息
- 姓名：Enbo
- 教育：麦考瑞大学（Macquarie University）通讯工程硕士
- 经历：10+ 年澳洲学习与工作经历，曾以 Sole Trader 个体商户形式承接运营、仓储与配送相关业务
- 求职方向：AI Agent 开发 / FDE 全栈工程师
- 证书与语言：EA 认证，PTE 84 / 雅思 9

## 技术栈
Python、FastAPI、TypeScript / React、LangGraph / ReAct、RAG、MCP、PostgreSQL / pgvector、Redis、Docker Compose、Nginx、Celery / RQ、Langfuse

## 项目经历

### P2 Yeb 学习与视频站（个人项目）
- 基于 FastAPI + PostgreSQL/pgvector + Redis/RQ + React + Docker Compose 的个人内容与面试平台。
- 实现面试题库 summary/detail 分离与 Redis 读穿缓存、知识库文章、带 HITL 的问答助手。
- 支持本地 Qwen4 与外部 DeepSeek 双 LLM 通道与四种策略；用 request_id 串联 Agent 运行记录与 Langfuse trace。
- 异步任务用 RQ + Redis，字幕 worker 用 PostgreSQL advisory lock + Redis 启动恢复锁避免重复执行。

### P4 Agent 电商（个人项目）
- 实现 MCP 工具注册与电商 Agent 编排：会话实体表做指代消解，写操作按 DAG 串行执行（查订单→校验权限/状态→幂等退款→扣库存→建新单→通知）。
- 工具 scopes 按租户/用户隔离，高风险写操作需二次确认，工具错误结构化回灌并缺槽位反问。

### P5 企业级知识库（个人项目）
- 文档解析、切分、向量检索与引用溯源，支持权限过滤与可追溯引用。

### P10 ProjectManager（个人项目）
- React 19 + FastAPI 异步 + PostgreSQL 16/pgvector + Redis 的项目管理与 AI 排期系统。
- AI 只输出任务顺序与依赖，日期由确定性调度器按工作日和容量计算；MCP 暴露 11 个只读/写工具，个人默认只读。

### ZB02 Deepresearch 2（个人项目）
- 深度调研 Agent：多源网页抓取、正文抽取、URL/正文/标题三层去重、BM25 + 向量 RRF 融合、事实校验与长报告分段生成，claim 可回链原文。

### P7E Agent Engineering Harness（个人项目）
- 面向 Agent 工程的测试、评估与发布门禁平台，关注评测集、可复现运行与质量回归。

## 自我评价
具备工程化思维和端到端落地能力，习惯把 LLM 能力放进确定性工程底座中，重视可观测性、权限边界与成本控制。`;