# 题库新增「新题区」与题库管理方案讨论

> 状态：讨论稿（2026-12-17）；**第一阶段已按第 3.1 节简化落地**：新建 `interview_questions` 表只存用户主动从模拟面试计划加入的新题，静态 428 题仍从 JSON 读，`interview_library` 合并展示；新题区 source=`AI生成`、group=`custom`（新题收藏）。编辑/下架、引用子表、旧题统一迁库等仍为后续讨论项。对应产品版本 `v7.6.1`，当前代码基线 `9762832`；实现记录见 `docs/interview/2026-12-16-interview-plan-ai.md` 第二十二节。

## 0. 先对齐需求

想解决的不是单一「加几道题」，而是四件事：

1. 题库里新开一个**「新题区 / 新题」区域**，能放新收进来的题；
2. **全局搜索和题库内搜索**能搜到这些新题，并且看得出来是新题；
3. 以后能**管理题库**：新增、编辑、下架、分类、补答案、补引用；
4. 题目至少要有：**题干、参考答案、引用/来源、创建时间、更新时间、类别**（软件 / 制造业 / FDE / Java 这类）。

下面先把现状说清楚，再比较 JSON、单表 JSONB、PostgreSQL 混合建模三种路子，最后给推荐方案。

## 1. 现状盘点（决定方案别拍脑袋）

### 1.1 题库目前是「静态 JSON 真源」

| 项 | 现状 |
| --- | --- |
| 题库真源 | `frontend/src/data/interview/questions.json`（约 1.17 MB） |
| 后端副本 | `backend/app/data/interview_questions.json`（构建时从真源覆盖） |
| 规模 | **428 题**：常规题 294、项目追问 56、手撕 78（`track = general / project / handwrite`） |
| 题目字段 | `id / group / groupLabel / resumeGroup / resumeGroupLabel / projectId / track / type / difficulty / source / bookId / bookPage / chapter / title / question / answer / oralAnswer? / contextNote? / followUps / rubric / tags / bookTitle?` |
| 读取方式 | `services/interview_library.py` 用 `lru_cache` 把 JSON 读进内存，做轻量词法打分 |
| 写入方式 | **没有运行时写入**；改题靠改 JSON → 重建镜像 → 重启容器 |
| 缓存 | 对象缓存 key 带 `data_version()`（两个 JSON 文件内容 SHA1 前 16 位），换文件后旧 key 自然失效 |
| 搜索 | `/api/interview/search` 同时搜题库摘要 + 知识库；前端 `InterviewSearch` 分「题库 / 知识库」两组展示 |
| 列表 | `/api/interview/questions` 支持 `q / group / qtype / source / track / project / offset / limit`，`limit` 上限 **400** |
| 前端题库页 | `QuestionBankTab` 一次拉 `limit=400` 的题库摘要，再在浏览器里筛选；当前 428 题，**已经存在「最多只展示 400 题」的截断隐患**，新题如果直接追加到 JSON 末尾更可能看不到 |
| 用户反馈表 | `interview_question_reports` 已存用户报错（题目、原因、说明、状态），说明「题库内容需要治理」已有雏形 |
| 已有关系数据 | PostgreSQL 17.12 + pgvector 0.8.7；`interview_attempts`、`interview_card_states`、`interview_question_reports` 都用字符串 `question_id` 关联题库；Alembic 管迁移；Docker 三容器（backend / worker / interview-worker）+ Redis |

### 1.2 现状的硬限制

- **不能在线改**：浏览器里加题、改答案、补引用都做不到；
- **没有时间字段**：`created_at` / `updated_at` / `published_at` 全都没有；
- **没有引用结构**：只有书的 `bookId / bookPage / chapter`，没有 URL、作者、引用片段、访问时间；
- **分类轴混在一起**：现在 `group` 是能力组（agent / llm / backend / delivery / bonus），`track` 是入口（常规 / 项目 / 手撕），`type` 是题型；并没有「软件 / 制造业 / FDE / Java」这种**行业 + 岗位 + 技术栈**分类；
- **搜索是内存词法**：428 题够用，但加管理后台后还要考虑「新题什么时候能被搜到」的缓存失效。

## 2. 用什么数据库？先排除两个方向

| 方案 | 结论 | 原因 |
| --- | --- | --- |
| 继续只把 JSON 文件当唯一真源 | **不推荐作为管理真源**，只保留为构建快照 / Lite 静态导出 | 运行时不能写；多用户下改文件要重建镜像；没有事务、并发编辑、审计；时间字段和引用关系全靠手写 JSON |
| SQLite 单独建题库库 | **不推荐** | 现在主链路已经是 PostgreSQL + pgvector + Redis；再引入 SQLite 会出现备份/迁移/多容器一致性问题，且没法直接复用现有连接池与 Alembic |
| MongoDB / 单独文档库 | **不推荐** | 题目量级只有几百到几千，没有必要多一个存储组件；PostgreSQL 的 `jsonb` 已经足够承载不固定字段 |
| Redis 当存储 | **不可以** | Redis 只做缓存（`cache_store` 的 L2），挂了会丢数据；题目真源必须落盘且有备份 |
| **PostgreSQL 主库** | **推荐** | 已经在用，多用户/事务/迁移/备份都现成；`jsonb` 处理弹性结构；`pg_trgm` 处理关键词；pgvector 做语义检索；还能和 `interview_card_states` / `interview_attempts` / `reports` 的 `question_id` 直接对齐 |

### 2.1 JSON 还是建表？不是二选一

建议采用**混合存储**，不是「全列化」也不是「全塞一个 JSON」：

| 数据类型 | 放法 | 例子 |
| --- | --- | --- |
| 需要筛选、排序、唯一约束、关联的 | 普通列 / 子表 | `id`、`status`、`zone`、`track`、`domain`、`created_at`、`published_at`、`question_id` 外键 |
| 展示用、结构可能变、很少单独筛选的 | `jsonb` 字段 | `rubric`（评分点数组）、`follow_ups`、`tags`、`extra`（外部元数据） |
| 一对多、需要查来源/去重/审计的 | 独立子表 | `citations`、分类关联、版本历史 |

一句话：**题目主表用 PostgreSQL；结构化数组用 JSONB；引用和分类用子表。** 这样既有数据库的约束和可管理性，又不会被「每加一个字段就改一次表」绑死。

## 3. 推荐表设计（两档，按落地力度选）

### 3.1 分阶段路线（推荐）

| 阶段 | 做法 | 好处 |
| --- | --- | --- |
| **第一阶段（最小可用）** | 新建 `interview_questions` 表，只放**新题区**的题；原 428 题仍从 JSON 读；`interview_library` 在汇总时合并 JSON + DB 新题 | 不动老题库，不冒迁移风险；很快能上线「新题区」和管理入口 |
| **第二阶段（统一真源）** | 把老 428 题用幂等脚本导入 `interview_questions`，标记 `origin='legacy_json'`；JSON 降为构建快照 / Lite 离线导出 | 全题库统一管理、统一时间字段和引用；后续 AI 生成题、人工新题都在一张表 |
| **第三阶段（可选增强）** | 题目正文触发增量 embedding，接现有 SiliconFlow `bge-m3` + `bge-reranker-v2-m3`；`pg_trgm`/向量混合检索 | 面向语义搜题，不再只靠字面匹配 |

如果暂时只想做「新题区 + 搜索能看到」，做第一阶段即可；如果目标是长期「题库后台」，直接按第二阶段设计表结构，避免两次建模。

### 3.2 主表：`interview_questions`

> 表名建议叫 `interview_questions`（当前库里没有同名表；现有是 `interview_question_reports` 等）。如果担心和 JSON 混，可用 `interview_question_items`，二选一即可。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `varchar(64)` PK | 公开题号，继续沿用字符串，和 `interview_attempts.question_id` / `card_states` / `reports` 兼容。新题建议用 `NEW-2026-0001` 或 `NEW-{ulid}`，**不要把分类写进 ID**（分类会改） |
| `zone` | `varchar(16)` not null default `'main'` | `main` = 原题库；`new` = 新题区。也可叫 `section`，关键是**不要复用 `track`**，否则前端「常规题/项目追问/手撕」三条线会被打乱 |
| `status` | `varchar(16)` not null default `'draft'` | `draft / published / archived`；只有 `published` 对用户可见、可进搜索和模拟面试池 |
| `track` | `varchar(16)` null | 兼容旧三入口：`general / project / handwrite`；新题区可按内容填 `general`，或留空由新题区自己展示 |
| `title` | `varchar(200)` not null | 题目标题 |
| `question` | `text` not null | 题干 |
| `answer` | `text` not null | 参考答案（详解，Markdown 文本） |
| `oral_answer` | `text` null | 面试口述版；没有就回退 `answer` |
| `type` | `varchar(24)` | 沿用现有题型：`concept / code / handwrite / debug / scenario / compare / troubleshoot / system / project / behavioral` |
| `difficulty` | `varchar(16)` | `基础 / 中档 / 高级 / 压轴`，可加约束 |
| `source` | `varchar(32)` | `书B/书C/书D/补充/项目/个人项目/人工新增/AI草稿` 等 |
| `domain` | `varchar(24)` not null default `'general'` | **行业/领域**主分类：`software / manufacturing / fde / java ...` 不建议只有一个泛分类，详见 3.3 |
| `legacy_group` / `legacy_group_label` / `legacy_resume_group` / `legacy_project_id` / `book_id` / `book_page` / `chapter` / `book_title` | 可空列或 `extra jsonb` | 为了兼容旧前端字段和 428 题导入；新题不强制填 |
| `tags` | `jsonb` not null default `'[]'` | 展示与词法搜索用，如 `["FDE","制造执行","MES","Python"]`；需要筛选再建 GIN 索引 |
| `rubric` | `jsonb` not null default `'[]'` | 评分点数组；当前 JSON 是数组 |
| `follow_ups` | `jsonb` not null default `'[]'` | 可能追问 |
| `extra` | `jsonb` not null default `'{}'` | 预留：`legacy_ref`、AI 生成元信息、导入批次等 |
| `content_hash` | `varchar(64)` not null | 规范化题干+答案+rubric 的 SHA256；用于去重、变更检测、决定是否重算 embedding |
| `version` | `integer` not null default `1` | 乐观锁；每次编辑 +1，避免后台并发覆盖 |
| `created_by` / `updated_by` | `integer` null FK `users.id` | 管理员操作审计；系统导入可为空 |
| `created_at` | `timestamptz` not null default now() | 创建时间（用户明确要） |
| `updated_at` | `timestamptz` not null default now() | 更新时间（用户明确要）；只在内容变化时更新 |
| `published_at` | `timestamptz` null | 发布进新题区/正式题库的时间；搜索「最近新题」按它排序 |
| `archived_at` / `deleted_at` | `timestamptz` null | 软删除/下架，不物理删，保留练习记录关联 |
| `embedding` | `vector(1024)` null | **可选、后置**：接 `bge-m3` 后由 `content_hash` 判定是否重算；第一阶段可不加 |

索引建议：

- `(zone, status, published_at desc)`：新题区列表与「最近新增」；
- `(track, status)`：常规/项目/手撕筛选；
- `(domain, role_family)` 或分类关联查询；
- `gin (tags)`（如果按 tag 过滤多）；
- `unique (content_hash)` 可先做**软去重**：真正完全相同题干+答案才拦，不要因为相似就拒绝入库；
- 全文搜索第一阶段可用 `pg_trgm` 的 GIN 索引（`title`、`question`）或继续用 Python 内存词法打分。428 + 几百道新题规模，不必一上来上复杂搜索引擎。

### 3.3 分类别只用一个 `category` 列

用户举的例子其实混了三个维度：

- **行业/领域**：软件、制造业、金融、医疗……
- **岗位/角色**：FDE、后端、前端、数据、测试、算法……
- **技术栈**：Java、Python、FastAPI、SQL、Redis……
- 另外还有现成的**题型**（概念/场景/排障）和**难度**。

如果把「制造业 + FDE + Java」塞进一个 `category` 字符串，后面筛选「制造业的 FDE 题」或「所有 Java 题」会很别扭。建议分两种落地：

**轻量版（第一阶段够用）**

- 主表放 `domain varchar(24)` + `role_family varchar(24)` 两列；
- 技术栈放 `tags jsonb`（或再加 `tech_stack jsonb`）；
- 前端筛选：行业下拉 + 岗位下拉 + 技术栈 chips。

**规范版（管理后台做大后推荐）**

- `question_categories`：`id`、`key`、`name`、`dimension`（`domain / role / tech / topic`）、`parent_id`、`sort_order`、`description`、`created_at`、`updated_at`、`unique(dimension, key)`；
- `question_category_links`：`question_id`、`category_id`、`is_primary`、`created_at`，唯一约束 `(question_id, category_id)`；
- 好处：分类字典集中维护、支持层级（如 `FDE -> 制造业 FDE`）、一题多分类、统计每个分类题量；缺点是比两个列多两张表。以当前需求，**轻量版先上、规范版按需迁移**是更稳的路径。

### 3.4 引用/来源：单独一张表更好

用户提到「甚至考虑他的引用」，建议区分两种需求：

| 需求 | 做法 |
| --- | --- |
| 只是随手记来源（书名/网址/博客），展示为主 | 主表存 `citations jsonb` 数组也可以，简单直接 |
| 引用要能查重、按来源统计、多个题共用一个来源、保留引用片段/页码、以后做知识库关联 | 独立表 `interview_question_citations` 更稳 |

`interview_question_citations` 草案：

| 字段 | 说明 |
| --- | --- |
| `id` | 主键（自增或 uuid） |
| `question_id` | FK → `interview_questions.id` `ON DELETE CASCADE`，索引 |
| `citation_type` | `book / official_doc / blog / repo / interview / internal / other` |
| `title` | 来源标题，如书名或文档名 |
| `author` / `publisher` | 可空 |
| `url` | 可空，但非空时校验 `http(s)`；同一题同一 URL 去重 |
| `locator` | 页码/章节/行号：`第 6 页 01 章`、`§3.2` |
| `quote` | 引用原文片段（可选，便于回答里标注出处） |
| `accessed_at` | 访问/核验时间，网址类来源建议记录 |
| `sort_order` | 展示顺序 |
| `created_at` / `updated_at` | 时间戳 |

旧题的 `book_id / book_page / chapter` 可以保留兼容，也可以导入时转成一条 `citation_type='book'` 的记录；**不要两套并存太久**，否则展示时要去重。

### 3.5 如果坚持全 JSON（备选）

如果短期完全不想建表，也可以在现有 `questions.json` 中给新题加：

```json
{
  "id": "NEW-2026-0001",
  "zone": "new",
  "title": "题目",
  "question": "题干",
  "answer": "参考答案",
  "oralAnswer": "",
  "category": {"domain": "制造业", "role": "FDE", "tech": ["Java", "Python"]},
  "citations": [{"type": "official_doc", "title": "文档", "url": "https://...", "locator": "第 3 章"}],
  "createdAt": "2026-12-17T10:00:00+08:00",
  "updatedAt": "2026-12-17T10:00:00+08:00"
}
```

优点：改动最小、Git 可追溯、Lite 离线包直接可用；缺点：**不能在线管理、每个人改都要重新发版、没有并发控制/审计、引用和分类无法做关系查询**。所以它只适合做**导出快照**，不适合做管理真源。可以把 PostgreSQL 作为真源，导出同结构 JSON 给 Lite / 离线版，两边格式保持一致。

## 4. 怎么插入 / 怎么管（比表结构更容易踩坑的地方）

### 4.1 ID 与幂等

- 旧题 ID：`B-1-1`、`X-PROJ-08` 等，**不要重排、不要复用**；`interview_attempts`、`card_states`、`question_reports` 都靠字符串 `question_id` 关联。
- 新题 ID：`NEW-{年份}-{4位序号}`（如 `NEW-2026-0001`）或 `NEW-{ulid}`；**分类不进 ID**，以后改分类不用改 ID。
- 导入/插入统一用 `upsert`：按 `id` 幂等；新插入记录 `created_at`，已存在且 `content_hash` 变化才更新 `updated_at` 并 `version+1`；内容没变不改时间，避免「一导入全变新题」。
- 历史记录不跟着改名：题目标题可以改，`interview_attempts` 里已有 `question_title` 快照不受影响；`reports` 也存了快照，可保留。

### 4.2 写入入口与流程

- **后台管理 API**：复用现有 admin 路由的权限模型（仅管理员可写），新增：
  - `GET /api/admin/interview-questions`（筛选、分页、含草稿）
  - `POST /api/admin/interview-questions`（新建草稿）
  - `PUT /api/admin/interview-questions/{id}`（编辑，带 `version` 乐观锁）
  - `POST /api/admin/interview-questions/{id}/publish`（发布进新题区/正式区）
  - `POST /api/admin/interview-questions/{id}/archive`（下架）
  - 引用、分类的增删作为同一事务提交；
- **批量导入**：独立脚本/命令，先 `--dry-run` 校验：空题干/空答案、重复 ID、重复 `content_hash`、非法 URL、分类不存在；通过再事务写入；记录导入批次到 `extra.import_batch`；
- **AI 生成题**：默认落 `status='draft'`、`source='AI草稿'`，**必须人工审核后发布**，不能直接进新题区/搜索结果，避免模型胡编进题库；
- **审计**：写操作复用 `system_event_logs`（已有统一事件表）或打印结构化日志；至少记录谁、什么时候、改了哪个 `id`、前后 `version`。

### 4.3 去重

- 第一层：`id` 主键；
- 第二层：`content_hash`（规范化：去多余空白、转小写、题干+答案）建唯一或普通索引；重复时返回已有题号让管理员决定合并；
- 第三层：相似度提示（可选）：`pg_trgm similarity(title, question) > 0.8` 或后续 embedding 余弦相似度，用于后台新建时提示「可能相似」，不自动拦截。

## 5. 「新题区」和搜索怎么接

### 5.1 区域定义：固定区 vs 时间窗

两种产品定义都能落到同一套数据模型：

- **固定新区**：`zone='new'`，管理员手动把新题放这里；后续可手动移到 `main`（归档/转正）；
- **最近新增**：不单独维护 `zone`，按 `status='published' AND published_at > now() - interval '30 days'` 动态展示；
- 推荐：**两者都留**。`zone='new'` 作为当前「新题区」；「最近新增」只是按 `published_at` 的排序/筛选；后台可一键把成熟新题 `zone` 改为 `main`。这样不会出现「放进去就永远算新题」或「改个时间就消失」的问题。

### 5.2 搜索与列表接口

现有结构：

- `GET /api/interview/search?q=...` → `{version, query, questions[], knowledge[]}`；
- `GET /api/interview/questions?...` → 分页摘要；
- 前端 `InterviewSearch` 按「题库 / 知识库」两组渲染。

建议：

1. `question_summaries` / `_QUESTION_SUMMARY_FIELDS` 增加 `zone`、`domain`、`roleFamily`、`publishedAt`（摘要不带答案）；搜索结果每项带 `zone: 'new'`，前端显示「新题」小徽标；
2. 搜索结果合并：老 428 题（JSON 或迁移后的库）+ 新题（DB）统一打分、去重、按分数排序；新题可给小权重/新题加权，但不牺牲相关性；另提供 `section=new` 或 `zone=new` 参数，题库页的新题区直接服务端过滤；
3. **修掉现在的 400 截断隐患**：`QuestionBankTab` 现在一次拉 `limit=400`，而题库已有 428 题；新题区应使用独立的分页/筛选请求（例如 `GET /api/interview/questions?zone=new&limit=60&offset=0`），或者新题区独立接口 `GET /api/interview/questions/new`，不要再把全部题拉到浏览器内存里过滤；
4. 新题发布后缓存要失效：现有 `data_version()` 是对 JSON 文件做 SHA1；数据库写入不会改变文件哈希。**必须加一个题库版本号**（例如 `app_settings.question_bank_revision` 整数，任何题目增删改/发布/下架 `+1`；缓存 key 带上它，或者把 `interview_library` 的 `data_version()` 改为「JSON 哈希 + DB revision」）。否则发表新题后，搜索/列表会被旧 L1/Redis 缓存挡住 10 分钟；
5. 模拟面试抽题、面试计划参考题（`random_question` / `select_plan_bank_references`）也走同一读取层：新题 `published` 后是否进入这些池子要有明确开关；建议默认进入，但可加 `include_in_mock` / `include_in_plan` 或过滤条件，避免还没审核完的题被模型拿去出题。

### 5.3 前端「新题区」形态（讨论选项）

- 方案 A：面试页主 Tab 加第四个「新题区」（现在：常规题 / 我的项目追问 / 手撕代码；新题作为第四个 tab 或放次级按钮）；
- 方案 B：在题库页顶部加一条「新题区」横向卡片/提示条，点进去过滤 `zone=new`；
- 方案 C：不新增 tab，只加筛选条件 `新题` + 搜索徽标——改动最小，但「新加一个区域」的存在感弱。

推荐 **A**：给「新题区」明确 Tab/入口，和手撕代码同级；题库页内用同一套筛选/学习状态（收藏、掌握、练习次数仍按 `question_id` 存 `interview_card_states`，新题天然兼容）。

## 6. 建议的落地顺序（讨论用，不是本轮实施）

| 步骤 | 做什么 | 产出 / 验收 |
| --- | --- | --- |
| 1. 决策 | 定「新题区」是固定区还是最近 N 天；定分类是轻量版（domain/role/tags）还是规范版（分类表）；定引用是否先 JSONB | 一页决策记录 |
| 2. 建表与迁移 | 新增 `interview_questions`（加引用子表/分类表按决策）；Alembic 迁移；不碰老 JSON | 迁移可回滚；老 428 题仍正常 |
| 3. 写入与合并读取 | 建管理 API + 导入脚本；`interview_library` 合并 JSON + DB 新题；加 `question_bank_revision` 缓存版本 | API 新增新题后 `/api/interview/search` 能搜到；刷新缓存即时可见 |
| 4. 前端新题区 | 新题 Tab / 列表 / 详情引用展示 / 搜索徽标；修 400 截断问题 | 桌面与移动端可用；新题有「新」标记、创建时间、引用 |
| 5. 老题迁移（可选） | 幂等导入 428 题到同一张表，标记 `origin='legacy_json'`，JSON 改导出快照 | 搜索/抽题/学习状态回归通过 |
| 6. 检索增强（后置） | 新题 embedding + rerank 接入现有混合检索；补测试 | 语义搜题可用，429/失败仍可降级到词法 |

## 7. 需要你拍板的几个问题

1. **新题区是固定分区还是「最近新增」时间窗？**（影响 `zone` 字段是否必要、题目会不会自动离开新区）
2. **类别用轻量版还是规范版？** 轻量版先上 `domain / role_family / tags`，还是直接建 `question_categories` + 关联表？
3. **引用要做到什么程度？** 只在题目里写 URL/书名（JSONB 够），还是要有独立引用表、引用片段、来源统计？
4. **老 428 题要不要立刻迁移到数据库？** 建议先合并读、后迁移；如果近期要做完整后台管理，也可以一次性迁完。
5. **谁可以改题？** 只管理员，还是以后「教师/面试官」也能提草稿由管理员审核？决定权限和审核流复杂度。
6. **AI 生成的新题进不进新题区？** 建议 AI 只产草稿，人工审核发布；是否要单独的「AI 草稿箱」入口？

---

**一句话建议**：用现有的 **PostgreSQL** 做题库管理真源，采用「**主表 + 引用子表 + 分类子表/维度列 + JSONB 弹性字段**」的混合模型；先让新题表与老 JSON 合并读，搜索带上 `zone` 和版本号缓存失效，再视需要迁移 428 道老题。JSON 保留为构建快照和 Lite 导出，不再承担运行时管理真源。

## 8. 已落地情况（2026-12-17，v7.7.0）

> 状态：讨论稿落地记录；第一阶段新题区与第二阶段的「内置完整版学习题库」已实现，编辑/下架、引用子表、老题整体迁库仍留待后续。

### 8.1 第一阶段：新题收藏区（`NEW-` 前缀，PostgreSQL `interview_questions`）

- 按本稿建议用 PostgreSQL 建表 `interview_questions`（迁移 `a7c8d9e0f1a2`）：主表字段覆盖 `id / user_id / zone='new' / status / track / type / difficulty / source / title / question / answer / group_key / group_label / resume_group / resume_group_label / chapter / tags / rubric / follow_ups / extra / content_hash / created_at / updated_at`；`content_hash` 做用户内题干去重，`extra`/`tags`/`rubric`/`follow_ups` 用 JSONB 承担弹性字段。
- 写入入口：计划生成结果每题「加入题库」或「全部加入题库」→ `POST /api/interview/questions`；自动推断 `track`（`handwrite / project / general`），幂等返回已有题号，并写 `system_event_logs`。
- 读取：`interview_library` 各接口接收当前用户新题，合并后新题排在静态题库之前；题库页来源筛选「AI生成」、分组「新题收藏」；个人学习状态仍按 `question_id` 存 `interview_card_states`。
- 暂未做：新题编辑/下架、引用子表、旧题迁库、AI 生成自动入库（仍需用户点按钮确认）。

### 8.2 第二阶段：四类内置完整版学习题库（静态 JSON 扩展，`FULL-` 前缀）

- 需求：在「120 分钟 / 20 题」模拟计划之外增加由 LLM 决定题数的「超全学习版」，并把常用完整学习题库直接预生成好，避免系统每次重复生成。
- 四类分类 key 与静态题库写入方式（**v7.7.7**）：
  - `full-agent-dev` 常规 Agent 开发 93 题（`FULL-AD-1001..1093`，8 个模块）
  - `full-agent-fde` 常规 Agent FDE 80 题（`FULL-FDE-1001..1080`，7 个模块）
  - `full-manufacturing-fde` 制造业 FDE 86 题（`FULL-MFG-1001..1086`，7 个模块）
  - `full-local-llm` 本地大模型与端侧部署 36 题（`FULL-LLM-1001..1036`，7 个模块）
- 仍按本稿「JSON 作为构建快照」定位：四类题库由 `backend/scripts/generate_full_banks.py` 预生成，再由 `import_full_banks.py` 幂等导入前后端 JSON 副本并生成 `frontend/src/data/interview/bankCounts.ts`；静态题库从 428 题增至 **723 题**（完整版 295 题），新增 `groups.complete = 完整版 · 学习题库` 与 `resumeGroups` 四个分类。旧版三类各 48 题（共 144 题）已于 v7.7.6 被替换。
- 题库页顶部完整版区域展示四类卡片（题数/已掌握，题量由 `FULL_BANK_COUNTS` 动态读取），计划页「完整版备选」可直接打开内置题库，也可选 `custom` 贴自定义 JD 走后端超全学习版分段续写。
- 缓存与 limit：题库列表接口单页上限由 400 提高到 1200，避免 723 题被截断；后续若迁入数据库，仍按本稿建议补 `question_bank_revision` 参与缓存 key。
- 详细分段续写、去重与验收见 `docs/interview/2026-12-16-interview-plan-ai.md` 第二十三节与第二十七节。