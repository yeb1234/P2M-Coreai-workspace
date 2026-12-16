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

export const DEFAULT_CANDIDATE_RESUME = `# 个人简历（默认模板 · 2026-12-16 更新，含 P12 / P12M；可直接修改或上传文件替换）

## 基本信息
- 姓名：Enbo
- 教育：麦考瑞大学（Macquarie University）通讯工程硕士
- 经历：10+ 年澳洲学习与工作经历，曾以 Sole Trader 个体商户承接运营、仓储与配送相关业务
- 求职方向：AI Agent 开发 / FDE 全栈工程师（制造业与企业软件方向）
- 证书与语言：EA 认证，PTE 84 / 雅思 9

## 技术栈
Python、FastAPI、TypeScript / React、LangGraph / ReAct、DeepSeek Harness、MCP、RAG、PostgreSQL / pgvector、Milvus、Neo4j、Redis、Celery / RQ、Docker Compose、Nginx、MinIO / S3、Langfuse

## 项目经历

### P12 企业 Harness 研发中台（个人项目）
- 基于 React + FastAPI + LangGraph + DeepSeek Harness + PostgreSQL + MinIO/S3 的研发中台，支持自动 / 半自动研发，覆盖 Agent 进度、交接、证据与多 Agent 交叉评审。
- 支持 simulated、headless 与 SDK 三类执行器：headless 面向无人值守流水线，SDK / 半自动模式面向需要多轮确认和人工审批的阶段；支持按 S1–S8 段位选择、暂停、恢复和重启续跑。
- 手写笔记、截图、命令输出、门禁结论和交接材料可作为证据关联到 run 与阶段；事件链、Agent 会话、Token 成本和阻塞状态可回放；多个 Agent 交叉生成和评审方案，S1–S8 闸门、交接单、证据包、评测结果和 Token 账与资产版本绑定，高风险发布保留人工审批，平均分不能覆盖硬门禁。
- 资产进入对象存储（MinIO / S3），业务数据库只保存元数据、索引和版本关系，文件二进制不落入 PostgreSQL。
- 配套 P12M 交互原型：按老板、交付、制造、质量、采购、财务六个视角组织，串联研发工艺、计划采购、制造质量和交付回款，并呈现 PLM / MES / QMS / ERP 与内网单向同步的集成边界。

### P2 灵境 CoreAI 学习助手（Personal Agent，个人项目）
- 基于 React + FastAPI + SQLite + Redis + Whisper + Docker 的 Personal Agent，提供 Web 端与 Windows 桌面端 exe，可从桌面进入学习工作台、视频检索和 Agent 对话。
- 日历、待办、笔记和番茄钟共用一套后台排程；番茄钟每 15 秒保存快照，支持跨设备续时。
- 支持聊天、当前视频、精确检索、覆盖总结、学习路线五种自动路由模式，保留十轮会话记忆；本地模型优先、外部模型兜底，可回答视频与知识点问题，并基于知识点生成自测题。
- 支持目标驱动排程：例如“把这门课排进这周”，Agent 先检索已有笔记和转录视频，给出对应片段与时间段，确认后创建日程、待办和笔记。
- 课程自动转写并切段，建立 FTS5 与向量双索引；检索链路包含查询改写、混合召回、重排和邻段补全，答案可跳转回原视频片段；独立监控台展示队列、GPU、WAV 缓存与模型状态，Docker + Redis + RQ 将转写、向量和总结拆成三类 worker，按台式机和笔记本队列分工运行。

### P4 Agent 商城（电商多 Agent 客服，个人项目）
- 基于 React + FastAPI + LangGraph + PostgreSQL + Redis 的面向外设商城的多 Agent 客服：主管 Agent 拆分多意图，导购、售后和订单子 Agent 串行派发，再合并为一轮回复；Redis 保存会话与订单上下文，转人工时保留前文。
- 商品、订单和售后工具统一接入二次确认、幂等键与审计落库；模型只提出操作建议，不直接修改订单状态。
- 无外部模型密钥时，可通过 Mock LLM 跑通工具 schema、路由、确认和审计；接入真实模型时只需替换 provider；支持 375px 移动端从商品咨询走到人工坐席，订单与上下文随交接传递。

### P5 企业级知识库底座（个人项目）
- 基于 React + FastAPI + PostgreSQL + Milvus + Neo4j + Redis/Celery，覆盖三级文档解析、权限隔离、缓存、引用回溯与质量评测。
- 文档解析按自研 OCR、收费 OCR、多模态兜底逐级升级；质量门禁逐页判断是否升级，预算门禁将高成本链路控制在约 10% 的页面；知识治理综合时间衰减、生效失效门控与 claim 级事实冲突检测，冲突按簇裁决。
- 同一套规则覆盖入库、模型调用、输出和日志四个出口；PII 识别采用格式校验、校验位、上下文和置信度四级链路，4 项防误报对照均为零命中。
- 检索融合 BM25 与向量召回，经 RRF、rerank 和引用回填生成结果；Ontology 约束类型与关系，Graph 提供共享实体和多跳线索，Wiki 提供带来源文件指纹的 claim 证据页，图 / Wiki 候选回 PostgreSQL 复核；ACL 前置过滤，缓存按租户隔离，并通过命中率、引用准确率和 P95 评估检索质量。

### P1 SlimTrack（健康管理 Agent，个人项目）
- 基于 FastAPI + MCP + PostgreSQL + Redis + JWT 的健康管理 Agent：支持在对话中记录体重、饮食、睡眠和运动，例如“掉了两斤”可生成体重事件；周汇总和原因分析综合体重、饮食与睡眠，规则负责计算，模型负责解释。
- MCP 提供 28 个 tools、7 个 resources、4 个 prompts；slimtrack://health 返回服务、PG 与 Redis 就绪状态，generate_health_report 返回结构化报告；19 个只读工具带 readOnlyHint 可并行调用，写工具通过幂等键去重。
- 安全与性能包括 JWT + PBKDF2 多租户认证、PG 行级安全 RLS、L1/L2 缓存与 singleflight 防击穿、Redis 滑窗限流；本地 Docker 与腾讯云运行同一套代码。

### P7 企业 Harness 资源管理（评测门禁，个人项目）
- 基于 FastAPI + SQLite + SQLAlchemy + Docker，用统一协议为 8 个项目执行回归、门禁判决，并输出可 replay 的证据包；发版前统一执行回归，输出 PASS / WARN / BLOCK / ROLLBACK，失败可定位到召回、上下文、引用或工具参数。
- 每个项目使用独立 adapter 和黄金集，新增项目不需要修改 Runner、指标或门禁；测试执行真实 Agent 链路与工具调用。
- 证据包包含资产 manifest 哈希、effective config、逐 case trace 和 JUnit 报告，fsync 后原子落盘，历史证据不被覆盖，支持单 case replay；门禁分四层独立判定，硬事实优先否决：ACL 泄漏、重复写或缺证据均直接 BLOCK，即使 correctness 为 0.99 也不能覆盖。

### P10 AI Project Manager（个人项目）
- 基于 React 19 + TypeScript + FastAPI + PostgreSQL/pgvector + Redis，集中管理 13 个项目、68 条清单、排期、日历和会议；管理层可查看项目组合，成员默认聚焦 P10。
- AI 排期只生成顺序、依赖和批次建议，具体日期由确定性调度器计算并检测冲突；写入前需要预览确认，人工锁定的排期不会被自动调度覆盖。
- MCP 提供 11 个工具（8 个读工具、3 个写工具），通过 code.tree / search / read 读取代码仓库；管理层可读取全组合，成员仅限 P10；写操作必须确认并记录审计；进度双口径存储互不覆盖，检索优先调用 P5 的 MCP 混合检索并以 PGVector 兜底，Redis 异常时 1.5 秒超时降级。

### P02 DeepResearch（深度调研 Agent，个人项目）
- 基于 React + FastAPI + LangGraph + PostgreSQL + Milvus 的深度调研 Agent：11 阶段流水线中，计划确认后才开始检索，未确认不启动后续执行；逐节点落库，断点续跑从原 thread_id 继续；SSE 逐 token 推流，90 秒无进展自动标停滞。

## 自我评价
具备工程化思维和端到端落地能力，习惯把 LLM 能力放进确定性工程底座，重视可观测性、权限边界、证据链与成本控制。`;

/**
 * 2026-12-16 第二版默认简历（3795 字，技术栈含 DeepSeek Harness，标题未带版本标记），
 * 仅用于把浏览器里已保存的旧默认值平滑迁移到当前模板。
 */
export const V2_DEFAULT_CANDIDATE_RESUME = `# 个人简历（默认模板，可直接修改或上传文件替换）

## 基本信息
- 姓名：Enbo
- 教育：麦考瑞大学（Macquarie University）通讯工程硕士
- 经历：10+ 年澳洲学习与工作经历，曾以 Sole Trader 个体商户承接运营、仓储与配送相关业务
- 求职方向：AI Agent 开发 / FDE 全栈工程师（制造业与企业软件方向）
- 证书与语言：EA 认证，PTE 84 / 雅思 9

## 技术栈
Python、FastAPI、TypeScript / React、LangGraph / ReAct、DeepSeek Harness、MCP、RAG、PostgreSQL / pgvector、Milvus、Neo4j、Redis、Celery / RQ、Docker Compose、Nginx、MinIO / S3、Langfuse

## 项目经历

### P12 企业 Harness 研发中台（个人项目）
- 基于 React + FastAPI + LangGraph + DeepSeek Harness + PostgreSQL + MinIO/S3 的研发中台，支持自动 / 半自动研发，覆盖 Agent 进度、交接、证据与多 Agent 交叉评审。
- 支持 simulated、headless 与 SDK 三类执行器：headless 面向无人值守流水线，SDK / 半自动模式面向需要多轮确认和人工审批的阶段；支持按 S1–S8 段位选择、暂停、恢复和重启续跑。
- 手写笔记、截图、命令输出、门禁结论和交接材料可作为证据关联到 run 与阶段；事件链、Agent 会话、Token 成本和阻塞状态可回放；多个 Agent 交叉生成和评审方案，S1–S8 闸门、交接单、证据包、评测结果和 Token 账与资产版本绑定，高风险发布保留人工审批，平均分不能覆盖硬门禁。
- 资产进入对象存储（MinIO / S3），业务数据库只保存元数据、索引和版本关系，文件二进制不落入 PostgreSQL。
- 配套 P12M 交互原型：按老板、交付、制造、质量、采购、财务六个视角组织，串联研发工艺、计划采购、制造质量和交付回款，并呈现 PLM / MES / QMS / ERP 与内网单向同步的集成边界。

### P2 灵境 CoreAI 学习助手（Personal Agent，个人项目）
- 基于 React + FastAPI + SQLite + Redis + Whisper + Docker 的 Personal Agent，提供 Web 端与 Windows 桌面端 exe，可从桌面进入学习工作台、视频检索和 Agent 对话。
- 日历、待办、笔记和番茄钟共用一套后台排程；番茄钟每 15 秒保存快照，支持跨设备续时。
- 支持聊天、当前视频、精确检索、覆盖总结、学习路线五种自动路由模式，保留十轮会话记忆；本地模型优先、外部模型兜底，可回答视频与知识点问题，并基于知识点生成自测题。
- 支持目标驱动排程：例如“把这门课排进这周”，Agent 先检索已有笔记和转录视频，给出对应片段与时间段，确认后创建日程、待办和笔记。
- 课程自动转写并切段，建立 FTS5 与向量双索引；检索链路包含查询改写、混合召回、重排和邻段补全，答案可跳转回原视频片段；独立监控台展示队列、GPU、WAV 缓存与模型状态，Docker + Redis + RQ 将转写、向量和总结拆成三类 worker，按台式机和笔记本队列分工运行。

### P4 Agent 商城（电商多 Agent 客服，个人项目）
- 基于 React + FastAPI + LangGraph + PostgreSQL + Redis 的面向外设商城的多 Agent 客服：主管 Agent 拆分多意图，导购、售后和订单子 Agent 串行派发，再合并为一轮回复；Redis 保存会话与订单上下文，转人工时保留前文。
- 商品、订单和售后工具统一接入二次确认、幂等键与审计落库；模型只提出操作建议，不直接修改订单状态。
- 无外部模型密钥时，可通过 Mock LLM 跑通工具 schema、路由、确认和审计；接入真实模型时只需替换 provider；支持 375px 移动端从商品咨询走到人工坐席，订单与上下文随交接传递。

### P5 企业级知识库底座（个人项目）
- 基于 React + FastAPI + PostgreSQL + Milvus + Neo4j + Redis/Celery，覆盖三级文档解析、权限隔离、缓存、引用回溯与质量评测。
- 文档解析按自研 OCR、收费 OCR、多模态兜底逐级升级；质量门禁逐页判断是否升级，预算门禁将高成本链路控制在约 10% 的页面；知识治理综合时间衰减、生效失效门控与 claim 级事实冲突检测，冲突按簇裁决。
- 同一套规则覆盖入库、模型调用、输出和日志四个出口；PII 识别采用格式校验、校验位、上下文和置信度四级链路，4 项防误报对照均为零命中。
- 检索融合 BM25 与向量召回，经 RRF、rerank 和引用回填生成结果；Ontology 约束类型与关系，Graph 提供共享实体和多跳线索，Wiki 提供带来源文件指纹的 claim 证据页，图 / Wiki 候选回 PostgreSQL 复核；ACL 前置过滤，缓存按租户隔离，并通过命中率、引用准确率和 P95 评估检索质量。

### P1 SlimTrack（健康管理 Agent，个人项目）
- 基于 FastAPI + MCP + PostgreSQL + Redis + JWT 的健康管理 Agent：支持在对话中记录体重、饮食、睡眠和运动，例如“掉了两斤”可生成体重事件；周汇总和原因分析综合体重、饮食与睡眠，规则负责计算，模型负责解释。
- MCP 提供 28 个 tools、7 个 resources、4 个 prompts；slimtrack://health 返回服务、PG 与 Redis 就绪状态，generate_health_report 返回结构化报告；19 个只读工具带 readOnlyHint 可并行调用，写工具通过幂等键去重。
- 安全与性能包括 JWT + PBKDF2 多租户认证、PG 行级安全 RLS、L1/L2 缓存与 singleflight 防击穿、Redis 滑窗限流；本地 Docker 与腾讯云运行同一套代码。

### P7 企业 Harness 资源管理（评测门禁，个人项目）
- 基于 FastAPI + SQLite + SQLAlchemy + Docker，用统一协议为 8 个项目执行回归、门禁判决，并输出可 replay 的证据包；发版前统一执行回归，输出 PASS / WARN / BLOCK / ROLLBACK，失败可定位到召回、上下文、引用或工具参数。
- 每个项目使用独立 adapter 和黄金集，新增项目不需要修改 Runner、指标或门禁；测试执行真实 Agent 链路与工具调用。
- 证据包包含资产 manifest 哈希、effective config、逐 case trace 和 JUnit 报告，fsync 后原子落盘，历史证据不被覆盖，支持单 case replay；门禁分四层独立判定，硬事实优先否决：ACL 泄漏、重复写或缺证据均直接 BLOCK，即使 correctness 为 0.99 也不能覆盖。

### P10 AI Project Manager（个人项目）
- 基于 React 19 + TypeScript + FastAPI + PostgreSQL/pgvector + Redis，集中管理 13 个项目、68 条清单、排期、日历和会议；管理层可查看项目组合，成员默认聚焦 P10。
- AI 排期只生成顺序、依赖和批次建议，具体日期由确定性调度器计算并检测冲突；写入前需要预览确认，人工锁定的排期不会被自动调度覆盖。
- MCP 提供 11 个工具（8 个读工具、3 个写工具），通过 code.tree / search / read 读取代码仓库；管理层可读取全组合，成员仅限 P10；写操作必须确认并记录审计；进度双口径存储互不覆盖，检索优先调用 P5 的 MCP 混合检索并以 PGVector 兜底，Redis 异常时 1.5 秒超时降级。

### P02 DeepResearch（深度调研 Agent，个人项目）
- 基于 React + FastAPI + LangGraph + PostgreSQL + Milvus 的深度调研 Agent：11 阶段流水线中，计划确认后才开始检索，未确认不启动后续执行；逐节点落库，断点续跑从原 thread_id 继续；SSE 逐 token 推流，90 秒无进展自动标停滞。

## 自我评价
具备工程化思维和端到端落地能力，习惯把 LLM 能力放进确定性工程底座，重视可观测性、权限边界、证据链与成本控制。`;

/**
 * 上一版默认简历模板（2026-12-16 首次 P12 版），仅用于把浏览器里已保存的旧默认值平滑迁移到新模板。
 * 用户手动编辑或上传过的简历不会命中，仍按用户内容保留。
 */
export const PREVIOUS_DEFAULT_CANDIDATE_RESUME = `# 个人简历（默认模板，可直接修改或上传文件替换）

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
 * 最早一版默认简历模板（简版），同样用于旧本地缓存平滑迁移。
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
具备工程化思维和端到端落地能力，习惯把 LLM 能力放进确定性工程底座，重视可观测性、权限边界与成本控制。`;

export function isLegacyDefaultResume(resume: string): boolean {
  const normalized = resume.trim();
  return (
    normalized === LEGACY_DEFAULT_CANDIDATE_RESUME.trim() ||
    normalized === PREVIOUS_DEFAULT_CANDIDATE_RESUME.trim() ||
    normalized === V2_DEFAULT_CANDIDATE_RESUME.trim()
  );
}

/** 当前默认简历在界面上的来源提示，用来一眼区分默认模板和用户自定义/上传内容。 */
export const DEFAULT_RESUME_VERSION_LABEL = '默认模板 · 2026-12-16 版（含 P12 / P12M）';