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

export const DEFAULT_CANDIDATE_RESUME = `# 个人简历（默认模板，可直接修改或上传文件替换）

## 基本信息
- 姓名：Enbo
- 教育：麦考瑞大学（Macquarie University）通讯工程硕士
- 经历：10+ 年澳洲学习与工作经历，曾以 Sole Trader 个体商户承接运营、仓储与配送相关业务
- 求职方向：AI Agent 开发 / FDE 全栈工程师（制造业与企业软件方向）
- 证书与语言：EA 认证，PTE 84 / 雅思 9

## 技术栈
Python、FastAPI、TypeScript / React、LangGraph / ReAct、MCP、RAG、PostgreSQL / pgvector、Milvus、Redis、Celery / RQ、Docker Compose、Nginx、MinIO / S3、Langfuse

## 项目经历

### P12 企业研发中台（Harness 交付治理，个人项目）
- 基于 FastAPI + React 19 + PostgreSQL/SQLite 的三层隔离研发中台：控制面管项目、流水线、门禁与证据；执行面预留 DeepSeek Harness 三档执行器（simulated / headless / SDK，默认 simulated）；展示面只走 HTTP API。
- 将交付拆成 S1–S8 闸门（方案、设计、实现、验证、评估、门禁、评审、发布），每次交接落验收条件、产物版本与证据包；支持按需选段、暂停/恢复、重启续跑，S8 自动补齐门禁和人工评审。
- 门禁采用 L1–L4 否决链：L1 硬事实（ACL 泄漏、重复写、缺证据等）直接 BLOCK，L2 指标阈值、L3 相对基线、L4 人工签字；阶段尝试保留 digest，历史结论固定 policy 版本。
- 资产版本不可变，文件正文按 sha256 内容寻址，业务库只存元数据、索引与版本关系，预留 S3/MinIO 存储切换；记录 Token 成本指标并接入可选 Langfuse trace。
- 配套 P12M 制造业协作原型：22 个页面、六角色视角，明确 Agent 只做认知层，排产/工单/库存等确定性状态由 PLM/MES/QMS/ERP 承担，写操作需权限校验与人工确认。

### P2 灵境 CoreAI 学习与面试平台（个人项目）
- 基于 FastAPI + PostgreSQL/pgvector + Redis/RQ + React + Docker Compose 的个人学习与内容平台，包含日历待办、笔记、番茄钟、视频转写检索与面试 Agent。
- 视频转写、向量化和总结拆成三类 RQ worker，Docker + Redis 队列分工；字幕 worker 用 PostgreSQL advisory lock + Redis 启动恢复锁避免重复执行。
- 面试题库支持 summary/detail 分离、Redis 读穿缓存与项目追问分轨；AI 模拟面试计划支持联网 JD、简历上传解析、时长/风格编排与 MD/HTML 导出。
- 问答助手接入 LangGraph HITL，支持本地 Qwen4 与外部 DeepSeek 双通道、请求级超时重试与 request_id → Langfuse trace 溯源。

### P4 Agent 商城（电商多 Agent 客服，个人项目）
- 基于 FastAPI + React + LangGraph + Redis + PostgreSQL，主管 Agent 拆分多意图后串行派发导购 / 售后 / 订单子 Agent，最后合并回一轮；转人工不丢会话与订单上下文。
- 商品、订单、售后等写操作统一走二次确认、幂等键与审计落库，模型只负责提议；工具 scopes 按租户/用户隔离，错误结构化回灌并缺槽位反问。
- 提供 Mock LLM 模式，无密钥也能跑通工具 schema、路由、确认与审计链路，切换真实模型只替换 provider。

### P5 企业级知识库底座（个人项目）
- 基于 FastAPI + PostgreSQL + Milvus + Redis/Celery 的多租户 RAG 底座，覆盖三级文档解析、切分、入库、检索、权限、缓存与评估。
- 检索采用 BM25 + 向量混合召回、rerank 与引用回填，租户/文档 ACL 前置过滤，缓存按租户隔离；评测跟踪命中率、引用准确率与 P95。
- 引入页级质量门禁与预算闸门控制 OCR/多模态升级成本，知识治理包含时间衰减、生效失效门控与 claim 级冲突检测。

### P1 SlimTrack（健康管理 Agent，个人项目）
- 基于 FastAPI + PostgreSQL + Redis + React，支持体重、饮食、睡眠、运动记录与聊天式录入；规则先算数据，模型只负责解释和归因。
- MCP 对外提供 28 tools / 7 resources / 4 prompts，19 个只读工具带 readOnlyHint，写工具幂等去重；使用 JWT + PBKDF2 多租户、PG 行级安全 RLS、L1/L2 缓存 + singleflight 与 Redis 滑窗限流。

### P7 企业 Harness 资源管理（评测门禁，个人项目）
- 8 个项目按统一的 adapter + 黄金集接入回归，输出 PASS / WARN / BLOCK / ROLLBACK 判决及可 replay 的证据包（资产 manifest 哈希、effective config、逐 case trace、junit）。
- 四层门禁独立判定，ACL 泄漏 / 重复写 / 缺证据等硬事实一票否决；失败可定位到召回、上下文、引用或工具参数。

### P10 AI Project Manager（个人项目）
- React 19 + FastAPI 异步 + PostgreSQL/pgvector + Redis 的项目管理台，覆盖项目、清单、排期、里程碑、日历与留言板；AI 只给出顺序/依赖，日期由确定性调度器按工作日与容量计算。
- MCP 暴露 11 个工具（8 读 / 3 写），code.tree/search/read 只读仓库，写操作必须 confirm 并审计；Redis 假死 1.5s 超时降级。

### ZB02 DeepResearch（深度调研 Agent，个人项目）
- 11 阶段调研流水线：计划确认后检索，逐节点落库，支持断点续跑与 SSE 推流；多源抓取后做 URL/正文/标题三层去重、BM25 + 向量 RRF 融合、claim 事实校验与引用回链。

## 自我评价
具备工程化思维和端到端落地能力，习惯把 LLM 能力放进确定性工程底座，重视可观测性、权限边界、证据链与成本控制。`;

/**
 * 上一版默认简历模板，仅用于把浏览器里已保存的旧默认值平滑迁移到新模板。
 * 用户手动编辑或上传过的简历不会命中，仍按用户内容保留。
 */
export const LEGACY_DEFAULT_CANDIDATE_RESUME = `# 个人简历（简版，可替换为你自己的简历）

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

export function isLegacyDefaultResume(resume: string): boolean {
  return resume.trim() === LEGACY_DEFAULT_CANDIDATE_RESUME.trim();
}