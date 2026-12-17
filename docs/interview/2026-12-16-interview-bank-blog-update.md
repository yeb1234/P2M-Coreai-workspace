# 面试题库更新报告：并入《技术博客.html》精选内容

> 状态：部分现行（2026-12-16 并入博客 32 题的留档；同日晚些时候提交 `04d6b5e` 又补了 6 道 P12 项目追问，当前题库 428 题，见文末「后续变化」）

- 日期：2026-12-16
- 来源：用户本地技术博客 `技术博客.html`（54 篇技术笔记，重点：系统设计 14 题、Java 架构师高频、企业 RAG 权限、RAG 缓存与语义去重、缓存三兄弟、Agent 长期记忆、Agent 评测、MCP 工程化、Agent 沙箱、AI 访问生产环境、Agent Harness、知识库四路线、后训练与对齐、AI 代码质量闸门）
- 方案：按要求继续走「老办法」——JVM 内 JSON 题库源文件 + 后端只读副本；本轮不引入数据库题库/版本维护系统
- 数据真源：`frontend/src/data/interview/questions.json`
- 后端副本：`backend/app/data/interview_questions.json`（与真源 SHA256 一致）

## 结果

| 指标 | 更新前 | 更新后 |
|---|---:|---:|
| 总题数 | 390 | **422（+32）** |
| general | 262 | 294 |
| project | 50 | 50 |
| handwrite | 78 | 78 |
| source=补充 | 102 | 134 |
| 知识库文章 | 12 | 12（未变） |

分组沿用现有 5 个 key，不新增 group：`backend` 196 / `agent` 147 / `llm` 58 / `delivery` 20 / `bonus` 1。新题统一 `source=补充`、`track=general`、`projectId=null`，`generated_from` 追加 `tech-blog-2026-12-16`。

## 新增 32 题

### 系统设计 14 题（12 题，group=backend，resumeGroup=backend-pipeline，chapter=补充 · 系统设计 14 题）
- `X-SYS-03` 系统设计面试 50 分钟怎么展开？常见失分点有哪些？
- `X-SYS-04` 设计 Booking.com 酒店预订平台
- `X-SYS-05` 设计 Instagram 社交平台
- `X-SYS-06` 设计 Online BookStore 在线书店
- `X-SYS-07` 设计 Spotify 音乐流媒体
- `X-SYS-08` 设计 Tinder 约会软件
- `X-SYS-09` 设计 Amazon 电商平台
- `X-SYS-10` 设计 Auth 身份认证与权限系统
- `X-SYS-11` 设计 LeetCode 在线判题平台
- `X-SYS-12` 设计 TikTok 短视频平台
- `X-SYS-13` 设计 Twitter
- `X-SYS-14` 设计 YouTube 视频平台

每题均带「先给结论 / 高层设计 / Deep Dive / 权衡与兜底」结构，覆盖防超卖、幂等、Saga、写扩散/读扩散、CDN 与转码状态机、缓存击穿雪崩等高频追问。

### Java 架构师高频题（9 题，group=backend，chapter=补充 · Java 架构师高频题）
- `X-JAVA-01` 线上 Full GC 变频繁，排查顺序是什么？
- `X-JAVA-02` 有了堆内存为什么还要 Metaspace？
- `X-JAVA-03` 线程池队列满了，四种拒绝策略怎么按业务选？
- `X-JAVA-04` volatile 能保证原子性吗？i++ 为什么会丢更新？
- `X-JAVA-05` Kafka 吞吐高就够了？延迟、重试、死信和对账怎么算？
- `X-JAVA-06` MySQL 慢查询怎么查？一条 SQL 的 QPS 上限怎么估？
- `X-JAVA-07` 分布式事务为什么先画「钱和库存哪一步不能错」？
- `X-JAVA-08` Agent 和微服务的故障模型差在哪？
- `X-JAVA-09` 架构面试的三层答法是什么？

### Agent / RAG / 工程 / LLM 补充（11 题）
- `X-RAG-05` RAG 缓存穿透和语义去重怎么设计？（group=agent）
- `X-RAG-06` Agent 长期记忆从写到忘怎么管？（group=agent）
- `X-RAG-07` 企业知识库选型：RAG、GraphRAG、LLM Wiki、Ontology 怎么选？（group=agent）
- `X-EVAL-01` Agent 评测为什么不能只看任务成功率？（group=agent）
- `X-SEC-02` 生产环境给 Agent 跑代码，沙箱要解决哪四层问题？（group=agent）
- `X-OPS-01` 让 AI 访问生产环境，IAM 角色分离和数据脱敏网关怎么设计？（group=agent）
- `X-MCP-03` MCP 接上之后，三大工程坑是什么？（group=agent）
- `X-AGENT-03` Agent Harness 是什么？和模型、框架差在哪？（group=agent）
- `X-ARCH-01` AI 生成代码的质量闸门怎么设计？（group=backend）
- `LLM-041` SFT 的 loss 怎么算？为什么 prompt 不参与 loss？（group=llm）
- `LLM-042` reward hacking 是什么？RLHF 怎么缓解？（group=llm）

## 存量题内容增强（5 题）

| 题号 | 更新内容 |
|---|---|
| `D-17` 缓存策略 | 用博客《缓存三兄弟》重写：穿透/击穿/雪崩三句话区分、分层防御、Cache Aside 写后删、版本水位防旧值回血、Outbox、对账、失效策略选型 |
| `C-058` 缓存与数据库一致性 | 改为完整一致性闭环：先更库再删缓存 + 重试/binlog + 版本水位 + 对账 + 短 TTL 兜底，强调没有共同事务、缩小窗口而非消除 |
| `C-115` 语义缓存 | 补 L1 精确指纹 + L2 语义、阈值标定、并发锁、权限/租户进 key、知识更新联动失效 |
| `C-141` Agent 记忆分层 | 补工作记忆、写入筛选、旧事实标记失效、四因子召回、分层压缩、遗忘与记忆评测 |
| `X-RAG-ACL-01` 企业级 RAG 权限 | 附「面试官四层追问 / 五个泄露场景 / 方案边界与成本」，含隐式向量密级、后置语义校验、权限中心故障降级 |

## 校验与部署

- 数据校验：422 题、ID 全局唯一，前后端两份 JSON SHA256 一致（`fae6024a3c06`）。
- 后端单测：`pytest tests/test_interview_library.py` 13 项通过（三处硬编码总数 390 → 422）。
- 前端单测：`npm test -- --run` 56 个测试文件 / 431 项全通过。
- 前端构建：`npm run build` 通过，`dist/` 已更新。
- 后端部署：`docker compose ... up -d --build backend` 重建完成；容器内确认 `count=422`，SHA256 `fae6024a3c06`。
- 本机访问：`http://127.0.0.1:12302`（admin/admin）。

## 边界说明

- 本轮只做 JSON 题库更新，不涉及数据库化、版本号维护、题目软删除等架构改造——这部分按用户要求后续单独设计。
- 手撕题目前仍是 78 题独立 track，与 general/project 分离；本轮未改前端交互。
- 新增答案基于博客原文提炼并做面试口述化整理，后续如发现与个人项目细节不一致，可在题目详情处继续精修。

## 后续变化（2026-12-16 晚，提交 `04d6b5e`）

- 题库由 **422 → 428 题**：`general` 仍 294，`project` **50 → 56**（新增 `X-DISK-P12-01`～`X-DISK-P12-06` 六道 P12 企业 Harness / 制造交付追问），`handwrite` 仍 78；项目归组由 17 个变为 **18 个**（新增 P12，6 题）。
- 前后端两份 `questions.json` 保持同源一致，当前 SHA256 前 12 位 `e4396203b49a`。
- 页面统计：428 总题数（B 34 / C 151 / D 53 / 补 140）。
- 测试基线更新：后端全量 **180 passed，2 skipped**；前端 **59 文件 / 451 用例通过**；前端构建通过。题库条数的硬编码断言已同步到 428。
- 同提交还补强了面试页助手意图、题目抽屉上下文与默认项目档案；`docs/interview/2026-12-16-interview-question-bank-refresh.md` 里的 390 题与 `docs/2026-12-16-interview-lite-portfolio.md` 里的 422 题均为各自时点快照。