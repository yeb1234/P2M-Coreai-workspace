# P2 面试安排与复盘助手交付记录

> 状态：现行（2026-12-16）
> 入口：`http://127.0.0.1:12302/#/interview` → 「面试安排」标签页

## 一、这次解决什么

把「面试前排期」和「面试后复盘」放在同一条流水线里：

- 每条安排对应一份 JD 快照，记录公司、岗位、薪资、轮次（一面 / 二面 / 三面 / HR 面 / 终面 / 其他）、轮次备注、面试官、形式（视频 / 现场 / 电话）、地点/链接、时长，以及**是否有高层领导、老板出席**。
- 保存安排时自动在 `schedule_items` 生成一条 `type=event` 的周历时间块（高优先级），说明里带轮次、出席领导、地点、JD 摘要与备注；取消/删除安排会软删对应时间块，恢复安排会清掉 `deleted_at` 恢复同一条，不会重复堆事件。
- 面试结束后写结构化复盘：结果（通过 / 等通知 / 未通过 / 未参加）、综合与难度 1–5 星、被问到的问题、答得好、答得不好、面试官反馈、下一步行动、跟进日期；每条安排最多一条复盘，重复保存覆盖原记录。
- 保存复盘后安排自动置为「已完成」并同步日历项为 completed。结果为「通过」或「等通知」时，卡片提供「安排下一轮」，一键预填原公司/岗位/薪资/JD 与下一轮轮次。
- 「复盘助手」当前是**确定性规则提示**：按轮次、高层/老板出席、面试形式生成面试前准备清单；按复盘结果给出下一步跟进提醒。不调用 LLM、不消耗每日 AI 额度，也不新增 RQ 队列。

## 二、后端

### 数据模型（`backend/app/models.py`）

| 表 | 模型 | 关键字段 |
|---|---|---|
| `interview_schedules` | `InterviewSchedule` | `id`、`user_id`、`company`、`role`、`salary`、`jd_text`、`jd_job_id`、`round_type`、`round_note`、`has_senior_leader`、`has_boss`、`interviewer_names`、`meeting_mode`、`location`、`scheduled_at`、`duration_minutes`、`status`、`calendar_item_id`、`notes`、时间字段 |
| `interview_reviews` | `InterviewReview` | `id`、`user_id`、`schedule_id`（唯一）、`result`、`overall_rating`、`difficulty_rating`、`questions_asked`、`went_well`、`went_poorly`、`interviewer_feedback`、`next_actions`、`follow_up_at`、时间字段 |

- 索引：`(user_id, scheduled_at)`、`(user_id, status)`、`(user_id, created_at)`、`interview_reviews.user_id`；`schedule_id` 唯一约束。
- 迁移：`backend/alembic/versions/2026_12_16_1500-b2c3d4e5f6a7_interview_schedules.py`（`down_revision=a1b2c3d4e5f7`）。DDL 全部带 `IF NOT EXISTS`，兼容容器启动先 `create_all` 的既有顺序，可重复执行。
- `jd_job_id` 只允许关联**当前用户**的 `interview_plan_jobs(kind=jd)` 任务；不是数据库外键，删除 JD 任务不会带走面试安排。

### 服务（`backend/app/services/interview_schedules.py`）

- 所有查询/修改都带 `user_id` 过滤，跨用户一律 404；字段/业务校验失败返回 422。
- `sync_calendar_item` 负责 `schedule_items` upsert：创建安排时用 `uuid4().hex` 建时间块并回写 `calendar_item_id`；更新时复用原 `id` 改标题、说明、`start_at/due_at`；`status=cancelled` 软删，恢复为 `scheduled` 清掉 `deleted_at`；`status=completed` 时把日历项置 `completed` 并保留 `completed_at`。
- 时间统一转本地 naive 分钟精度，与现有 `ScheduleItem` 存储口径一致（前端用 `toMinuteISOString` 同源口径，避免 UTC 8 小时偏移）。
- 删除安排时同时删复盘并把日历项软删；不物理删除 `schedule_items`，保留日历回滚记录。

### 路由（挂在现有 `/api/interview` router 下，router 总数仍 19）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/interview/schedules` | 当前用户全部安排（含复盘摘要、`calendarLinked`、`needsReview`），按时间倒序；`cached_api("interview_schedules", ttl=15)` |
| POST | `/api/interview/schedules` | 新建安排并同步日历；201 |
| GET | `/api/interview/schedules/{id}` | 单条详情 |
| PATCH | `/api/interview/schedules/{id}` | 修改字段或 `status`（`scheduled/completed/cancelled`），同步日历 |
| DELETE | `/api/interview/schedules/{id}` | 删除安排、复盘并软删日历项 |
| PUT | `/api/interview/schedules/{id}/review` | 新增/更新复盘（upsert），安排与日历项置为 completed |
| POST | `/api/interview/schedules/{id}/sync-calendar` | 手动重新同步周历（例如用户在周历误删了时间块） |

写接口统一 `@invalidate_api_cache("interview_schedules", "schedule")`，周历 `GET /api/schedule-items` 的 15s 缓存会同时失效。

## 三、前端

- 入口：`InterviewPage` 新增 `schedule` 标签页，懒加载 `InterviewScheduleTab.tsx` + `InterviewScheduleTab.css`，不新增侧栏页面/路由。
- API/类型：`frontend/src/lib/interviewScheduleApi.ts`（安排、复盘、sync-calendar、轮次选项与下一轮映射）。
- 页面能力：
  - 顶部 4 项统计：待面试、待写复盘、已复盘、通过率（有终态结果时计算 `通过 / (通过 + 未通过)`）。
  - 状态筛选（全部 / 待面试 / 待写复盘 / 已复盘 / 已取消）与关键词搜索（公司 / 岗位 / 轮次 / 面试官 / 地点）。
  - 新建/编辑弹窗：公司、岗位、薪资、轮次、轮次备注、面试官、JD 快照（可点「读取最近生成的 JD」，读取 `GET /api/interview/plan/jobs/latest?kind=jd` 的 done 结果，并从同用户本地计划表单 `p2.interview.plan.v1` 补全空的公司/岗位/薪资）、高层领导/老板勾选、时间、时长、形式、地点/链接、备注。
  - 卡片：轮次/高层/老板徽章、时间与时长、形式地点、面试官、周历同步状态、JD 可折叠快照、面试前准备清单、复盘摘要、操作按钮（写复盘/编辑复盘、安排下一轮/跟进下一轮、查看周历/同步周历、编辑、取消/恢复、删除）。
  - 复盘弹窗：结果、综合/难度星级、被问问题、答得好/不好、面试官反馈、下一步行动、跟进日期，以及复盘助手提示。
  - 保存/取消/恢复/删除/同步后都会调用 `useScheduleStore.getState().loadItems()` 刷新周历缓存；「查看周历」通过 `useUIStore.getState().setActiveView('calendar2')` 切到周历页。
- 日期存储：提交前用本地 `YYYY-MM-DDTHH:mm:00`，不使用 `toISOString()` UTC 字符串。

## 四、验证（2026-12-16 实测）

| 项目 | 结果 |
|---|---|
| 后端新增用例 `backend/tests/test_interview_schedules.py` | 4 passed；覆盖新建即写日历项、字段说明、修改/取消/恢复/手动同步复用同一条日历项、复盘 upsert 与完成状态、删除清理、用户隔离 404、参数与 JD 任务归属校验 422 |
| 后端全量 pytest（隔离测试库 + Redis DB 1） | **184 passed，2 skipped**（31 个测试文件） |
| 前端新增用例 `frontend/src/__tests__/interviewScheduleTab.test.tsx` | 3 passed；覆盖列表与取消联动周历、读取最近 JD 并补全表单/创建、复盘保存后一键安排下一轮 |
| 前端全量 Vitest | **60 文件 / 454 用例通过** |
| 前端构建 `npm run build` | 通过（含 `tsc -b`） |
| 容器部署与数据库迁移 | 已重建 `backend` / `frontend` / `worker` / `interview-worker`；生产库 `alembic_version=b2c3d4e5f6a7`，`interview_schedules` / `interview_reviews` 表已存在；`GET /health` 返回 200；未登录访问 `GET /api/interview/schedules` 返回 401（路由已注册） |

> 后续：同日 v7.3.1 流式修复把 Alembic head 推进到 `c3d4e5f6a7b8`，前端基线更新为 60 文件 / 455 用例，后端仍 184 passed / 2 skipped；v7.4.0 生成日志与历史记录把 Alembic head 推进到 `d4e5f6a7b8c9`，前端基线 60 文件 / 457 用例、后端 185 passed / 2 skipped，产品版本 7.4.0；v7.5.0 资料档案把 Alembic head 推进到 `e5f6a7b8c9d0`，前端基线 60 文件 / 458 用例、后端 188 passed / 2 skipped，产品版本 7.5.0；v7.6.0 面试助手读屏与知识库接入不新增迁移，Alembic head 仍为 `e5f6a7b8c9d0`，前端基线 60 文件 / 459 用例、后端 191 passed / 2 skipped，产品版本 7.6.0。当前版本口径见 `CHANGELOG.md` 顶部与 `docs/guides/versioning.md`。

本轮未重跑 Playwright E2E，未做真实账号在浏览器里的写入/复盘端到端验收；前端构建与后端路由已有自动化测试覆盖，但页面交互仍需在登录态下人工点一遍。

## 五、已知边界

- 「复盘助手」目前不做 LLM 自动总结，避免增加额度与长任务依赖；提示内容全部由本地规则生成。
- 安排状态 `completed` 仅由复盘保存推进；如未来要允许「只完成不写复盘」，需在 PATCH 路径补对应 UI 入口。
- 周历跳转目前只切到周历页，不自动定位到具体周；`Calendar2Page` 当前以「今天所在周」为初始视图。
- 列表读取使用服务端 15s 缓存 + 写后失效；前端列表请求 `cacheTtlMs: 0` 且所有写操作后会清空前端 GET 短缓存。