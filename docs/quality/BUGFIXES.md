# BUGFIXES

> 状态：现行（最后校对 2026-12-17）

> **用途**：记录修过的缺陷，按等级 + 时间倒序。每条都要能对应到一次提交。
>
> **维护约定**：修完 bug 当天追加一条，写清「现象 / 根因 / 修法」，
> 并在末尾带上提交 hash 前 7 位。修完发现根因不是最初以为的那个，
> 就把错误判断也留下来 —— 这部分对后来的人最有用。
> 功能变化记 `CHANGELOG.md`，性能改动记 `PERFORMANCE.md`。

## 严重等级说明

本项目采用 P0-P3 四级，与业界（Google SRE / ITIL 事件分级）对齐：

- **P0 致命**：数据丢失、服务不可用、安全问题（越权/泄露）、核心链路完全阻断。
  要求立即修复，修复后必须写清根因与影响范围。
- **P1 严重**：主要功能不可用或结果错误、性能严重退化（如接口超时）、
  有数据不一致风险。要求当天修复。
- **P2 一般**：次要功能异常、体验明显受损但有绕行方案、边界条件 bug。
- **P3 轻微**：文案/样式/日志等不影响功能的问题。

标注格式：`[P1] 标题 —— 现象 / 根因 / 修法`，一行写完，细节多的用子列表。

---

## P0 致命

### 2026-11-16

- **[P0] 无主会话可被任意登录用户读取** —— 93 个会话里 87 个 `user_id` 为空，
  代码写的是 `if session.user_id is not None and ...: raise 404`，无主会话直接放行，
  任何登录用户都能读到别人 162 条对话消息。
  根因：单用户时代的历史数据，隔离判断只做了「有值时校验」。
  修法：数据侧把 87 条归给最早的 admin，代码侧收紧为「无主会话仅 admin 可读」；
  统一 404 而非 403，避免泄露「这个 id 存在」。`2e19b3c`

- **[P0] 私有笔记可被匿名枚举下载，且会被 AI 覆盖** —— `ensure_video_note` 只按
  `video_id` 查、不看 `scope`，重新转写会覆盖用户私有笔记；同一函数被不鉴权的
  `GET /api/videos/{id}/notes` 调用，匿名即可读正文。私有笔记还写在
  `output/user-notes/{user_id}/note-{id}.md`，而 `/output` 整个挂成静态目录，
  `user_id` / `note_id` 都是自增整数，可枚举下载任何人的笔记。
  修法：加 `scope == "shared"` 过滤；接口加鉴权并去掉「没有就建一条」的写副作用；
  私有笔记改写到 `work_dir`（不经 nginx / StaticFiles），迁移时清掉旧位置残留。
  实测公开路径 404。`d139edc`

- **[P0] 助手会话可被劫持** —— 拿到别人的 `session_id` 就能往其会话里写消息，
  而该会话历史会被塞进 prompt，问一句「把上面的对话总结一下」即可读走对方内容。
  根因：`ensure_session` 按 id 查到就返回，不校验 `user_id`。
  修法：归属不符当作不存在（新建会话），本人仍能拿回原会话。`d139edc`

- **[P0] Agent 工具跨用户读笔记** —— 问「我以前记过什么」会返回别人的私有笔记
  标题和正文前 200 字，LLM 原样回吐。
  根因：`search_notes` 没有任何 user 过滤。
  修法：按 `notes.py` 同样的可见性规则过滤（shared + 自己的 private）。`d139edc`

- **[P0] 观看进度是全局的** —— B 看到第 42 分钟，A 打开首页就从 42 分钟开始；
  完成状态显示的是「最后一个看它的人」。
  根因：`latest_watch_map` 的 `group_by` 没有 `user_id`，
  `/continue/last`、`/history/recent` 也没有鉴权（写入时是带 user_id 的，只有读侧漏了）。
  修法：所有读取按 user 过滤，匿名不返回进度。`d139edc`

- **[P0] 管理端 22 个端点零鉴权，LLM API Key 明文可读** —— `/api/admin/*`
  可以读 LLM Key 明文、清空队列、改写模型地址；`/api/auth/migrate` 可被任意调用
  （能建号 + 覆盖任意用户的 kv 数据）；`/api/assistant/models` 与 `connection-test`
  用调用方传入的 `base_url` 发请求，等于把服务器当内网探测器。
  修法：路由级 `require_admin` 一处覆盖全部；Key 返回 `__MASKED__` 占位符，
  收到占位符时保留原值；SSRF 面收敛为管理员 + 只允许 http/https
  （不做内网 IP 黑名单，否则本地 LM Studio 127.0.0.1 会被废掉）。`5a82093`

- **[P0] 密码与令牌体系不可用** —— 密码是无盐 SHA-256；JWT 签发后收不回，
  改密码后旧令牌仍然有效；登录无任何限流。
  修法：PBKDF2-HMAC-SHA256(600k)，旧哈希登录成功后透明重写；
  新增 `users.token_version`，改密码 +1 使历史令牌立即失效；
  JWT 24h → 12h；登录双维度限流（IP 30 次/15min 兜底 + 账号 8 次/15min），
  Redis 挂时放行不阻断。`5a82093`

- **[P0] 明文口令写进 localStorage，「修改密码」是假的** —— 登录页「记住密码」
  存明文口令；设置页改密码只改了浏览器 IndexedDB 的哈希，后端不知道，
  用户以为改了，下次还能用旧密码登录。
  修法：只记用户名，密码交给浏览器凭据管理器；改密码改走
  `/api/auth/change-password`。`fb5f573`

- **[P0] 长事务压住 videos 表，导致迁移卡死、整站 502** —— 重建 backend 后容器
  Up 但 unhealthy，日志停在「初始化 schema」，`ALTER TABLE videos` 等了 12 分 30 秒。
  根因：缩略图 worker 的 4 个线程把 `db.query(Video)`（拿到 ACCESS SHARE 锁）
  和 `db.commit()` 之间夹了 ffmpeg（0.3–2 秒），4 个读锁让 DDL 永远排不上。
  同类还有 `background_handlers.handle_thumbnail` 与
  `embedding_pipeline.index_video`。
  修法：三处改成「短事务读 → 无事务做耗时操作 → 短事务写」；
  迁移 DDL 加 `SET LOCAL lock_timeout = '20s'`，卡住时立刻报错而不是无声等待。`b43def6`

- **[P0] 去重脚本误删同名不同目录的视频** —— 第一版按 `title` 分组，
  把 `day-03/00-回顾`、`day-05/00-回顾`、`day-06/00-回顾` 当成重复。
  发现后从 1.7GB 备份完整回滚（DROP DATABASE → CREATE → pg_dump 恢复）。
  修法：改按「规范化相对路径 + 文件大小」分组，`D:/ITJC/前端/...` 与 `/videos/前端\...`
  归一到同一个 key；修正后先 dry-run + 抽查再执行。
  结果 videos 28654 → 14327，三条同名视频全部保留。`1283035`

- **[P0] 前端便签在多人共用一台机器时串台** —— 便签原来只存 IndexedDB，
  而 IndexedDB 是浏览器级、不是用户级：A 写的笔记，B 登录后还能看见。
  修法：走 `user_data` 云端同步（按 user_id 隔离），本地仅在云端为空时作为种子；
  登录后用 `initNotesSync()` 等 token 出现再接线，防抖 2 秒推送。`12785c4`

### 2026-11-15

- **[P0] 多用户下画像/统计混入别人的数据** —— `profile.py` 的 `resolve_user_id`
  解析出 id 却用入参过滤，传 `None` 时统计全库；`watch_events` 有 `user_id`
  但写入时从不赋值，`watch_history` 根本没有这一列。
  后果：数字看起来完全合理，实际是「你的画像里混进别人的学习时长」。
  修法：补列 + 按 user 过滤，迁移时把 NULL 归属给 owner。`5a82093`

---

## P1 严重

### 2026-12-16

- **[P1] 桌面端 P2M Desktop 断网刷新白屏，离线页实际从未加载成功** —— 用户反馈 exe 桌面端偶尔断网一刷新就白屏，只能看到空白或 Chromium 自带错误页。
  根因有三层：① `main.cjs` 在 `did-fail-load` 回调里同步调用 `win.loadFile(offline.html)`，此时上一次失败导航未收尾，`loadFile` 继承 `ERR_CONNECTION_REFUSED` 的 rejection，离线页没有加载；② `will-navigate` 把 `file://` 离线页也当外部链接拦截（`shell.openExternal`），离线页导航被阻断；③ 失败导航后 Chromium 仍会对错误页再发 `did-finish-load`，若此时按 URL 重置离线状态会跳过延迟加载的离线页。前端另有路由懒加载 chunk 断网失败无 ErrorBoundary 导致整页空白的问题。
  修法：桌面壳延迟 60ms 待失败导航收尾后再 `loadFile(offline.html)`；`will-navigate` 放行本地 `offline.html`；`did-finish-load` 在离线切换期不清状态；新增内联兜底页、渲染进程异常退出自动恢复（`render-process-gone`）、`did-fail-provisional-load` 兜底、`ERR_ABORTED` 忽略；F5 / Ctrl+R / Ctrl+Shift+R 统一走安全刷新；离线页每 3 秒探测服务并自动重连，保留手动重试按钮与 `online` 事件；前端新增 `AppErrorBoundary` 与 `vite:preloadError` 15 秒冷却单次自动刷新。桌面壳 1.0.1 + 前端 7.6.1；Electron 实测在线 F5、断网 F5 / 菜单重载、启动即离线、服务恢复自动重连、手动按钮与打包后 exe 均通过。

- **[P1] 面试计划生成过程与历史结果不可追溯** —— 生成中/失败只有容器 stdout，页面刷新后旧计划和 JD 无法找回，也无法复用参数或删除。
  修法：新增 `interview_plan_jobs` 事件日志表 `interview_plan_job_logs`（迁移 `d4e5f6a7b8c9`，按 `job_id/user_id` 索引），双写标准 JSON 日志与 DB（`submitted/enqueued/started/stage/first_output/retry/done/failed/recovered`，写失败只降级）；新增 `GET /api/interview/plan/jobs` 历史分页、`GET /.../{id}/logs`、`DELETE /.../{id}`（进行中 409、跨用户 404，删除同步清日志）；前端新增「生成历史」面板支持查看结果/复用参数/日志/删除；超时收敛为计划 900s / JD 600s / 队列 20 分钟。`7.4.0`

- **[P1] 120 分钟面试计划放大超时后仍约 300 秒报 `502 - fetch failed`，且生成时看不到输出** —— 本地 Strata 模型下，即便把 P2 超时调到 900s，120 分钟 / 20 题仍在约 300s 失败。
  根因有两层：① Strata 网关的 Node/undici 非流式 fetch 约 300s 超时，引擎约 301s 仅生成 ~4777 tokens 即被取消；② LangChain 1.8.10 的 `ChatOpenAI` 在构造时显式传了 `streaming=False`，`BaseChatModel._streaming_disabled` 会让 `model.stream()` 静默退化回非流式 `invoke()`，所以请求仍未走流式，依旧被网关掐断。
  修法：`_invoke_plan` / `_invoke_jd` 对本地通道显式传 `streaming=provider == "local"`，`_local_stream_text` 用 `model.stream()` 收增量；新增 `interview_plan_jobs.progress_text`（迁移 `c3d4e5f6a7b8`）按 1.5s / 240 字符落库由前端轮询预览；计划本地超时 1800s / 预算 1830s、JD 1200s / 1230s、队列 job timeout 40 分钟。真实 120 分钟 / 20 题 304.1s 完成，4.9s 见首段增量，跨过 300s 无 502。`c657dc0`（超时随后在 v7.4.0 收敛为计划 900s / JD 600s / 队列 20 分钟，见 `CHANGELOG.md` 与 `docs/interview/2026-12-16-interview-plan-ai.md` 第十三节）

- **[P1] 120 分钟模拟面试计划在本地模型下必超时** —— 页面报 `面试计划生成服务暂时不可用：local: Request timed out.`，20 题（约 120 分钟）在本地 Qwen4 下生成到一半被掐断。
  根因：本地通道默认 `timeout_s=180`、业务侧 `timeout_s=220`、`max_tokens=3400` 对 20 题长 JSON 输出不够，且重试总耗时没有预算概念。
  修法：`llm.py` 增加测试阶段下限 `LOCAL_TEST_TIMEOUT_FLOOR_S=300`，本地通道取 `max(显式值, local_timeout_s, 300)`；`local_timeout_s` 默认与生产库值调到 600；`interview_plan.py` 本地计划 900s / 预算 930s、JD 600s / 预算 630s；`_plan_max_tokens()` 按题量算（20 题=10200，上限 12000）；前端 / nginx 超时同步对齐。实测 120 分钟计划 296s 完成 19 题。`dda9ec7`

- **[P1] 模拟面试计划刷新页面就全部丢失、多人无法按用户区分** —— 生成中刷新或切走页面，结果和进度全没了；任务也没有用户归属与去重，重复点击会重复扣额度。
  根因：`POST /api/interview/plan/generate` 与 `/plan/jd` 同步等 LLM 返回 200，状态只在浏览器内存与单次 HTTP 连接里；没有任务表，也没有用户维度。
  修法：项目已有 RQ + Redis 栈上新增 `interview_plan_jobs` 任务表（按 `user_id + kind` 隔离，部分唯一索引去重）与独立 `interview-worker` 队列 `p2:queue:interview_plan`；接口改 202 入队 + `GET /jobs/{id}`、`/jobs/latest?kind=` 按用户查询（非本人 404）；worker 原子抢单、最多 2 次重试、最终失败只退一次配额、启动恢复 + 20s 对账；前端 2s 轮询、挂载恢复、当前 Tab 按账号持久化。`e5cde73`

### 2026-11-16

- **[P1] AI 任务假「处理中」卡死，重试无用** —— 视频页一直显示「正在生成字幕和总结」，
  任务中心「0 运行 / 1 排队」几小时不动。
  根因：worker 被强制重启（Docker/OOM）时 RQ 把 job 移到 failed，
  但进程已死，`_handle_job_failure` 没机会写回 DB；启动恢复只处理 running/cancelling。
  修法：`sync_db_queue_to_rq` 改用 `get_status()` 判断活跃（原来 `fetch_job` 会从
  failed/finished registry 找到同名 job 而误判已入队）；新增运行期
  `reconcile_stuck_ai_jobs` 挂在列表接口上自愈，只处理 queued（running 重投会双跑）。`b94d3be`

- **[P1] 有字幕无总结时补不上** —— 视频已有字幕，总结却一直是空的，点重试也没用。
  修法：恢复逻辑区分「缺字幕」与「缺总结」，缺总结单独补生成。`b94d3be`

- **[P1] 卡在 running 的僵尸任务无人接管** —— 上一条 `reconcile_stuck_ai_jobs` 只扫 `queued`，
  漏了一类真实故障：worker 重启时 `requeue_interrupted_ai_jobs` 先把 DB 的 running 改成 queued，
  但 RQ 把旧 started job 标 abandoned→failed 是**延迟发生**的；若发生在之后，DB 停在 running，
  而自愈函数只扫 queued，永远没人管，前端一直显示「正在转写」（日志可见 `AbandonedJobError`）。
  修法：扫描范围扩到 `queued` + `running`，判定仍以 RQ 真实状态为准（started 视为活跃不动，
  找不到 / failed 才重投）；重投后 job 自身状态一并复位成 queued（原来只复位 video，
  job 停在 running 会导致显示不一致）。`a357a8c`

- **[P1] 任务取消 / 续写 / 重启恢复三处失效** ——
  - 单个取消：`running` 直接返回 `running_not_cancellable`，用户点取消没反应。
    修法：接入已有的 flag 机制（`cancel_job` + 步骤边界检查），状态标 `cancelling`，
    worker 在下一个边界抛 `Job cancelled`。
  - 取消 flag TTL 3600s 比任务超时（4h）还短，长任务后半段取消静默失效。
    修法：TTL 提到 `AI_JOB_TIMEOUT_SECONDS + 3600`。
  - 续写不清 flag、RQ 里旧 job 残留：修法为 resume 开头 `clear_job_cancelled`，
    并清理 failed/finished registry 里的同名 job。`5d526fe`
  优雅取消的完整实现（`cancelling` 状态、步骤边界中止、video 回 idle）在 `7a6c657` 补齐。

- **[P1] 转写任务 180 秒超时** —— RQ 默认 job timeout 180 秒，长视频必然失败。
  修法：改为 4 小时。`5a56f66`

- **[P1] 双 worker 抢同一个队列** —— backend 的 lifespan 会拉起内嵌 worker，
  compose 里又有独立 worker 服务：两个 worker 抢队列、互相把对方注册当僵尸清掉，
  表现为「明明有 worker，任务一直排队」。
  修法：加 `AI_WORKER_EMBEDDED` 开关（默认 true 保留单进程部署，compose 设 false），
  同时把 worker 纳入 compose，重启不再丢任务。`262d6d9` `b43def6`

- **[P1] rerank 把「都不相关」当成调用失败** —— 模型被要求在都不相关时返回空数组，
  但代码 `if not reranked: return candidates[:keep]` 把空数组和异常当成同一种情况，
  统一 fallback 回原序 —— 等于把模型唯一能说「没有」的机会吞掉。
  修法：空数组返回 `[]`，只有异常才 fallback。`17e3fe3`

- **[P1] `rerank_score` 两条分支语义相反** —— LLM listwise 分支里第 1 名得 0 分
  （越小越相关），cross-encoder 分支是 `round(score, 4)`（越大越相关），
  同一个字段名两个方向，消费方只能当黑盒。
  修法：统一为 [0,1] 越大越相关，LLM 按返回条数线性归一化；
  确认全项目该字段只被序列化输出、没有排序/过滤依赖，排序仍用 RRF fused score。`e8e447c`

- **[P1] 画像统计口径错误** —— 完成率分母只算新埋点导致恒为 0；`notes_count`
  数的是全库笔记（不加 user_id / scope），所有用户看到同一个数字，
  还把 AI 生成的 shared 笔记算成「我写的」。
  修法：分母并入 watch_history 既有记录；`notes_count` 改为
  `scope='private' AND user_id=本人`。线上实测 8770 → 0（那 8770 正是 AI 产物）。`32b82f9` `e8e447c`

- **[P1] 近 7 天学习时长少算 8 倍，连续天数被清零** ——
  - `get_recent_activity` 用「取最近 200 条明细再求和」当统计，200 条覆盖不到一天，
    报出的「近 7 天」是 44 分钟（实际 338 分钟）。
    修法：聚合走 SQL，只有明细才 LIMIT。
  - 连续学习天数从「今天」往前数，昨天没学就归零。
    修法：从最近学习日往前数，断档超过一天才清零。
  - `recommend_next_videos` 按「收藏 + 更新时间」从全库取 300 个，
    给做 RAG 的人推 SaaS 架构设计。
    修法：按目标技能检索并过滤已看过/入门级。`f74587e`

- **[P1] 待办存在两套互不相通的数据** —— 待办页用 `scheduleStore`（后端表），
  周历/统计/隐私用 `todoStore`（IndexedDB）。后果：待办页加了东西周历看不到、
  统计数字对不上、隐私设置「清空待办」清的是本地残留。
  修法：三处统一从 `scheduleStore` 取，`todoStore` 彻底删除。`421298a` `4908f1b`

- **[P1] 番茄钟做了 4 轮，待办进度还是 0** —— `pomodoroStore` 只读待办
  （算 plannedPomodoros），从不写回，而进度条读的是 `todo.pomodoroCount`。
  修法：`completePhase` 的 work 分支把这一轮记到关联待办
  （`pomodoroCount +1`、累加 `totalFocusMinutes`），排除虚拟待办 id、
  跳过已软删除条目；新增联动单测。`306197f`

- **[P1] 番茄钟数量与时间双向推算三处失效** ——
  - 反向推算只在「开始日期 + 开始时间都填了」时生效，只填截止时间或什么都不填时
    选数量毫无反应。修法：三种情况都有明确行为（保持开始改截止 / 保持截止反推开始 /
    用下一个整点作开始）。
  - 初始值落在下拉列表之外：`ALLOWED_POMODORO_ROUNDS` 硬编码，
    而 `longBreakInterval` 可配到 10，设成 5/9/10 时 `<select>` 显示空白。
    修法：按 interval 动态生成候选（跳过 interval+1 这一档）。
  - 填开始时间时顺手把「当前时间下一个整点 +1 小时」写进截止，与用户随后填的时间无关，
    7 小时的时长被推成 8 个番茄。修法：只填开始时间，截止交给明确路径。`3702554`

- **[P1] `/api/auth/migrate` 必定 500** ——
  `u.get("passwordHash", hash_password(""))` 的默认参数在调用前就求值，
  而 `hash_password("")` 第一行就 raise；即使 `passwordHash` 存在也必抛。
  修法：先取值再判断，缺哈希用随机密码占位。`d139edc`

- **[P1] 学习路径永远不会自动完成** —— 前端进度 100%，状态永远停在 active。
  根因：`sessionmaker` 配了 `autoflush=False`，`step.status = done` 只改内存，
  紧接着的 COUNT 走数据库看到旧值 → siblings 永远 ≥ 1。
  修法：count 之前 `db.flush()`。`d139edc`

- **[P1] 4 条长事务路径（同一类问题的第二批）** ——
  `stream_video` 用 `Depends(get_db)`，连接在响应发送完毕后才关闭，
  一个几 GB 视频可以传一小时，等于一小时 idle in transaction，同时占死连接池一个连接；
  `get_sprite_sheet` 首次请求现场抽帧；`generate_missing_thumbnails / sprites`
  把全表 1.4 万条视频实例化只为挑 3 条候选；`upsert_video` 在事务里跑 ffprobe（30s）。
  修法：全部改成三段式（短事务读 → 无事务做耗时操作 → 短事务写）。`d139edc`

- **[P1] 转写实际跑在 CPU + small 模型上** —— 配置里写的是 whisper.cpp + large-v3，
  实际一直是 faster-whisper + small + int8 + CPU。
  根因三层：compose 的 environment 是白名单，`WHISPER_*` 从没进过容器；
  `WHISPER_ENGINE=whisper.cpp` 指向 Windows `.exe`，Linux 容器跑不了；
  装 CUDA 后 `libcublas.so.12` 找不到（nvidia wheel 的 .so 不在系统库路径）。
  修法：compose 透传相关变量 + 挂载模型缓存；Dockerfile 在 `INSTALL_CUDA` 时
  写 ld.so.conf 并 ldconfig；模型改走 ModelScope 镜像并固化下载脚本。
  实测 50 秒音频 6.34s（7.9x 实时）。`b0ded7e`

- **[P1] 检索命中错表，返回「另一个东西的文本」** —— 切语义块时 `fetch_segments`
  忘记跟着换表，chunk id 与字幕 id 空间重叠（都从 1 开始），
  用 chunk id 查字幕表不报错，只返回错误内容，表现为「命中结果是 2-4 字碎片」。
  修法：改检索源时连带改所有按 id 查元信息的地方。`670e5e2`

- **[P1] 新设备登录后用默认值覆盖云端真数据** —— `idbStorage.getItem` 在登录态
  只读云端，返回 `null` 就直接 return、不回读本地：新设备 → 云端没这个 store →
  用默认值 → 用户改一下 → 默认值推上云端 → 旧设备真数据被覆盖。
  修法：优先级改为「云端 > 本地兜底 > null」，并加 `bootstrapLocalToRemote()`
  把本地有、云端没有的 store 补推上去。`a232804`

- **[P1] 删除用户接口 500** —— `delete_user` 注释写着「按依赖顺序手工清」，
  实际 11 张有 `user_id` 外键的表只清了 8 张，漏 `notes` / `calendar_events` /
  `memory_items`，用户有任一数据就撞外键。
  修法：补齐三张表；实测修复后 6 张表残留全为 0。`306197f`

- **[P1] 长视频转写必然超时** —— 所有任务共用固定 4 小时超时。
  2 小时视频在 CPU + small 下约需 1/5 实时（约 10 小时），到点被 RQ 强杀；
  反过来 20 分钟短片真卡死时白占 worker 四小时。
  修法：按视频时长分配 —— `时长 × 3 + 30 分钟`，夹在 1 小时到 12 小时之间
  （2 小时 → 6.5 小时，4 小时合集 → 12 小时封顶），`duration` 缺失回落 4 小时；
  批量入队时一次查出这批视频的时长，不逐条 query。`7a6c657`

- **[P1] 对话失败只给「服务内部错误，请附带 request_id 反馈」** ——
  上游的 requests 异常直接穿透到全局兜底处理器，被兜成 500；
  用户在设置页/对话里分不清是 key 错了、地址少了 `/v1`、还是模型服务没启动。
  修法：新增错误分类（network / auth / not_found / rate_limit / upstream /
  bad_response / config / unknown）与人话描述，端点在内部捕获后按语义返回 **502**
  （不用 401/403，否则前端 `apiFetch` 会当成会话失效踢回登录页）；
  对话同步接口同样处理，未知错误才落到通用文案。`6811894`

- **[P1] 对话只走外部模型，外部一挂整条链路就失败** —— `run_chat` 里写死了
  `build_chat_model("external")`：既不看设置页的兜底策略，也没有本地兜底；
  429 时还是「失败一次就直接换」，容易一路撞墙。
  修法：按 `fallback_order(policy)` 依次尝试 —— 方向由设置页的「兜底方案」决定
  （`external_first` → external→local，`local_first` → local→external，
  `external_only` / `local_only` 只有一个、不降级），不是固定的「外部失败退本地」；
  同一 provider 内只对 429 / 5xx / 超时做指数退避（1s、2s、4s，默认 3 次；
  退避间隔上限 `max_delay_s=8s`；上游给 `Retry-After` 就听它的），
  401 / 403 / 404 立刻换下一个；
  同时加 provider 级节流：外部通道两次调用至少隔 0.3s，撞到限流/上游故障后
  整个通道冷却（冷却等待上限 `_max_sleep_s=10s` —— 这与上面的退避间隔上限
  是两个参数，不要混成一个）；本地通道串行，避免并发把单模型进程打爆。
  用 `CallMeta` 记录「是否降级、从哪降、试了几次、花了多久」，
  降级提示写进总结任务的消息（`已从 external 降级到 local（原因）`）；
  对话的 `provider` / `degraded_from` 随流式 done 事件返回；界面提示在 `35dfb1d` 接入（assistant 消息下方显示「已从外部降级」，按消息归属，历史加载后仍可见）。
  遗留：重试期间后端不发 SSE 事件，前端表现为静默等待，只有降级成功或彻底失败才有信号。`6811894`

> 注：meta（章节线索）与 degraded_from（降级提示）已在 `35dfb1d` 接入对话界面；
> 视频库搜索页的列表项仍未渲染 meta。

- **[P1] 设置页保存的模型配置不生效** —— 设置页写数据库 `app_settings`，
  但 `llm.py` 的 `resolve_config` 读的是环境变量 `EXTERNAL_LLM_*` / `OPENAI_*`。
  只有转写总结读 DB，所以「改了设置、对话还是走老配置」，
  用户会以为是自己填错了。修法：配置解析改为以 DB 为准、环境变量兜底，
  让设置页保存后立即对对话链路生效。`6811894`

### 2026-11-15

- **[P1] 检索结果大面积错误（8 条查询 4 条完全错）** —— 根因不是参数，
  是检索单元为平均 9 字的字幕碎片：命中的是「恰好包含关键词的 5 字碎片」，
  扩展成 90 秒段落后变成「看起来相关的一大段闲聊」，比碎片更糟。
  修法：改成语义块检索（约 565 字/块），扩展逻辑随之删除。
  8 条查询准确率 25% → 100%。`8d86e49` `6bee489` `670e5e2` `17e3fe3`

- **[P1] 助手两条对话路径行为不一致，提示词改了不生效** —— 非流式 `/chat`
  走的是旧模板 RAG 流程，压根不走 chat_agent；前端两个端点都在用，
  于是「改了三轮提示词都没效果」。
  修法：`/chat` 也切到 Agent，复用 `ensure_session + append_message + run_chat`。`a2df9dc`

---

## P2 一般

### 2026-12-17

- **[P2] 超全学习版只出 48 题且界面像被 24000 字截断** —— 现象：本地模型生成超全学习版时，界面显示「已输出 24,000 字符」，最终只得到 48 题，用户误以为输出在 24000 字处被截断。根因有两条且互相独立：① 实时进度字段 `progress_text` 只保留尾部 24000 字缓存，前端又只取尾部 5000 字展示，但标题按 `activeProgressText.length` 显示「已输出 24,000 字符」；实际结果不受影响，失败任务 `d21f86c3` 落库 48 题 / 49304 字符。② 48 题来自本地完整版 `FULL_PLAN_MAX_BATCHES_LOCAL=6 × compact batch_size=8`，第 6 批模型仍返回 `done=false` 且有 5 个 nextTopics，是被硬上限截停；全局另有 120 题上限。
  修法：本地与外部统一 `FULL_PLAN_BATCH_SIZE=10`、`FULL_PLAN_MAX_BATCHES_*=16`、`FULL_PLAN_MAX_QUESTIONS=160`；本地完整版不再套用标准模式 60 字 / 80–140 字压缩口径；续写提示加入 `coveredTopics`、全部已生成题干与 8–15 模块的 `coveragePlan`；单批 JSON 解析失败只重试当前批一次；分批进度写任务日志；实时预览文案明确为尾部预览并说明不是结果截断；本地完整版预算 1500s、RQ 单次 job timeout 提到 1800s，并在预算不足时提前收尾保留已生成题目。`本轮 v7.7.4 提交`

- **[P2] 助手推荐视频时，标题简写/少空格就变黑色普通文字不可点** —— 回答里写「《27：对你的上级，做到4点职业准则》」，数据库真实标题是「27：对你的上级，做到4 点职业准则，就一定能成为职场赢家」，旧逻辑用 `Video.title.ilike("%原文%")` 精确包含匹配，省略后半句或空格/标点不同就匹配不到，前端只能渲染成无链接的黑字；同一视频在正文里出现两次不同写法时，旧 `seen_ids` 还会吞掉第二次链接。
  根因：正文《标题》反向映射只做原始字符串 SQL `ILIKE`，没有归一化，也没有优先使用本轮检索命中；前端又直接在渲染后的 HTML 上全局 replace，会误伤代码块里的《...》。
  修法：新增 `services/video_mentions.py`，先信任本轮 `references`/检索 trace，再按去空白、标点、全半角、大小写归一化后的标题做包含/相似度打分回表兜底；按不同书名号写法分别保留映射，不再按 `video_id` 去重吞二次提及。前端抽出 `lib/chatVideoLinks.ts`，用 DOMParser 只替换正文文本节点，跳过 `code/pre/a`。新增后端 5 条、前端 3 条回归；后端相关 14 条与前端全量 62 文件 472 用例通过，`npm run build` 通过。历史会话读取 `/api/assistant/sessions/{id}/messages` 时也会按新规则补一次缺失的正文链接，旧消息刷新后同样能点。`20f9bb4`、`5824d60`

- **[P2] 硅基流动 embedding / rerank 遇 429 直接降级，批量回填阻塞实时检索** —— 检索高峰期上游限流时，embedding 旧实现固定退避、不读 `Retry-After`，连 4xx 参数错误也会重试，而且锁住整个批量请求导致实时查询排队；rerank 一次 429 就直接返回 `None`，掉到更慢的 LLM listwise（5000ms 量级），搜索明显变慢。
  根因：`embeddings.py` / `rerank_client.py` 没有客户端 RPM/TPM 限流与共享冷却，重试策略不区分 429、5xx 与 4xx；embedding 的 Session 锁粒度过大。注意两层等待不要混为一谈：LLM 429 的计算等待上限是 30s（`RATE_LIMIT_MAX_WAIT_S`），`ProviderThrottle` 共享冷却单次封顶 10s；embedding/rerank 的退避上限分别是 30s / 20s（带 ±20% jitter）。
  修法：新增 `services/upstream_rate_limit.py`（共享 RPM+TPM 60s 滑动窗口、429 原因分类、`Retry-After` header/body 解析、指数退避 ±20% jitter、共享冷却）；embedding 总尝试 5 次、rerank 4 次，429/5xx/408/409/425/网络异常重试，其余 4xx 快速失败；Session 锁只包单次 POST；耗尽后维持纯词法 / LLM listwise 降级。`aa59ca7`

### 2026-12-16

- **[P2] 右侧助手展开挤窄内容区时，面试页标题被压成竖排单字** —— 1706px 窗口同时打开左侧导航与右侧「灵境小助手」后，主区仅约 930px；`PageTitle` 标题/副标题被压成最左一列逐字换行，操作按钮横占一行，首屏英雄区被推出屏幕。
  根因：共享 `PageTitle` 外层 `sm:flex-row` 未允许换行；左侧标题容器没有 `flex-1` 最小基准宽度，右侧 action 包裹 `shrink-0`；`InterviewPage.css` 的 `.iv-title-actions` 虽有 `flex-wrap`，但父级不收缩且媒体查询只看 viewport，不感知右侧面板挤压。
  修法：`PageTitle.tsx` 外层加 `sm:flex-wrap`，标题区在 `>=640px` 设 `flex: 1 1 320px`，操作区去掉 `shrink-0` 改为 `min-w-0 max-w-full`；全局 CSS 与 `.iv-title-actions` 允许换行对齐。实测右侧助手展开标题可读、按钮换行。`c657dc0`

- **[P2] 填 20–30K 但 AI 生成 JD 仍写 10–20K** —— 用户把薪资改到 20–30K，生成结果标题与薪资仍是「10–20K 初级/中级」。
  根因：JD prompt 写死了「10–20K」岗位级别约束，没有按用户输入动态校准。
  修法：新增 `_salary_guidance()` 按用户填写薪资动态校准岗位级别，要求标题与薪资概览严格使用用户薪资，未填时才回落通用口径。`bd4061c`、`33e1580`

- **[P2] 简历区只有单一默认模板，不能上传简历文件** —— 「载入我的简历」只能恢复内置默认模板，用户自己的 MD/DOCX/PDF 简历无法导入。
  根因：前端只有默认模板载入，后端没有解析上传文件的接口。
  修法：新增 `services/resume_parser.py` 与 `POST /api/interview/resume/parse`（支持 `.md/.markdown/.txt/.docx/.pdf`，5MB 上限、文本 12000 字、解压体积保护、加密/扫描 PDF 可读报错，不落盘不耗 AI 额度）；前端拆成「上传简历文件」与「恢复默认简历模板」。`bd4061c`、`33e1580`

### 2026-11-20

- **[P2] 笔记 AI 面板切走再回来状态丢失** —— 打开 AI、点润色后切到别的页面或别的笔记，再切回原笔记，面板、加载态和结果全没了；慢请求完成也回填不到原笔记。
  根因：`aiOpen` / `aiLoading` / `aiSummary` / `aiPolished` / `aiTodos` / `aiEvents` 都是 `MarkdownNotesPage` 的局部 state，组件卸载或 `activeNote.id` 变化即清零；异步结果又被组件内 `aiRunRef` 拦截。
  修法：新增 `noteAiStore`，按 `noteId` 保存面板、当前 tab、加载态、结果和动作回执；请求生命周期放进 store，关闭只隐藏不取消，重新打开恢复上次 tab。实测 Demo / Lite / Media 三套 profile 均通过；新增 5 条测试，前端全量 52 文件 / 406 用例通过。`0a0cb83`

### 2026-11-16

- **[P2] 缩略图失败无限重试** —— 扫描条件是 `thumbnail IS NULL`，损坏文件永远
  生成不出缩略图，每轮扫描重试一次，白烧 ffmpeg 还刷日志。
  修法：新增 `thumbnail_attempts` / `thumbnail_failed_at`，3 次后放弃，
  成功时清零；给两个手动出口（单个重试 / 全部已放弃清零）；
  线程池和后台任务两条失败路径都记账（只算一处会让手动重试绕过计数）。`c16231b`

- **[P2] 上一轮的检索片段跟着新问题跑** —— 同一会话接着问新问题，检索还没回来的
  那几秒，界面挂的还是上一轮的片段（标「检索到的片段（回答生成中）」）。
  根因：流式临时片段区块读的是 `references` state，它只在 done 时写入、从不清空。
  修法：`sendMessage` 开头 `setReferences([])`；按消息归属渲染的部分不受影响
  （每条历史消息自己带 references）。`9a13650`

- **[P2] 同一条片段在列表里出现两次** —— 标题完全相同的重复视频（早期扫描路径
  变化留下的）`video_id` 不同、内容是同一个，`dedupeReferences` 只按 `video_id`
  去重，于是同一片段列两条。
  修法：两层去重 —— 先按 `video_id` 留最高分，再按「标题 + 起始秒」去一次。`9a13650`

- **[P2] 运行中转写的取消按钮被前端遗留禁用** —— 后端取消链路早已支持：转写循环
  每处理一个字幕段就检查 cancel flag，faster-whisper 的 segments 是生成器，可在
  步骤边界中断；但前端 `VideoAiJobCenter` 里 running 任务的 X 按钮仍是
  「运行中不可停止」禁用态（后端不支持时代留下的）。
  修法：放开按钮，提示改为「停止这个任务（当前步骤结束后退出，通常几秒内）」，
  并补 `cancelling` 状态显示（转圈 + 禁用，避免重复点）。实测运行中取消 5 秒内
  `transcribing → cancelled`，video 回 idle。`a357a8c`

- **[P2] 401 连锁清理，用户被踢回登录页并刷一堆报错** ——
  登录后并发重载 8 个 store，cookie 失效时 8 个请求同时 401，
  触发 8 次 `clearSession()`。
  修法：加 `authExpiredHandled` 标记只认第一次，`markSession` 时重置。`421298a`

- **[P2] 刷新后聊天只剩纯文字** —— `references` / `mentioned_videos` / `lastIntent`
  存在组件 `useState` 里，从没写进 message，zustand 持久化的 messages 里没有这些字段。
  修法：三个字段写进 `ChatMessage`，done 事件里 `updateMessage` 回写，渲染改从 message 读。`2a28f92`

- **[P2] 引用片段随新消息清空** —— 发下一条消息时上一轮的引用消失。
  修法：引用按消息保存，面板从「最后一条有 references 的 assistant 消息」取。`7714595`

- **[P2] 相关片段顺序不稳定** —— 最相关的有时不在第一条，取决于上游返回顺序。
  修法：显式按相关度降序排序，不依赖上游。`97f3521`

- **[P2] 部分相关片段没有文件路径** —— 词法通路返回的片段不带 `filepath`。
  修法：词法检索也补上路径字段。`f13735c`

- **[P2] 日历与周历「保存为待办」默认值不一致** —— 同一个事件在日历里默认勾选、
  周历里默认不勾，表现为「有时同步、有时不同步」。
  修法：两处统一默认值。`812d323`

- **[P2] 「学得怎么样」被识别成知识问答** —— 意图模板识别偏差，答非所问。
  修法：该说法归入学习总结；相关片段改为按意图生成而不是一律检索。`ed4041d`

- **[P2] AI 生成笔记把「手写笔记」统计冲满级** —— 每个转写视频自动生成一条
  `source='ai'` 的笔记，demo 账号显示笔记 8770 篇，等级直接冲到 Lv.8。
  修法：只统计手写笔记，回到 Lv.3（1078 经验 / 998 分钟）。`079806f`

- **[P2] 主题只换了一半** —— 新增主题后底色变了，但待办统计卡、笔记便签等
  彩色块纹丝不动，因为项目里有 416 处硬编码颜色，CSS 变量管不到。
  修法：按「前缀 + 色值」建映射表分批变量化到 60 处；分类色与便签色有意保留。`cbb55da` `03058b9`

- **[P2] 撤销后重做，待办创建失效** —— `todoStore` 迁移到 `scheduleStore` 过程中
  redo 分支丢了创建调用。修法：补回 redo 的创建路径，并补 114 行 store 单测。`4908f1b`

- **[P2] 相关片段挂在「最后一条」而不是各自回答下** —— 引用是组件级状态：
  上一轮的片段会出现在新回答下方；本轮没检索到时，界面要么显示过期片段，
  要么整块消失。`7714595` 只做到「不随新消息清空」，归属仍是全局的。
  修法：`references` 写回每条 assistant 消息，渲染时各取各的；
  流式过程中的片段放临时区，回答完成后转交给消息。`3ffa9f3`

- **[P2] 纯知识问题也塞视频卡片** —— 问「什么是 GC 算法」会推四条不相关视频，
  因为 `knowledge-qa` 一律触发检索；用户看起来像答非所问，还白花一次 rerank。
  修法：`knowledge-qa` 与「认不出意图」都改为内容判断 —— 问题里出现
  视频 / 课程 / 教程 / 哪一节 / 讲过 这类词才给卡片；`course-recommend` 仍然一定给。`3ffa9f3`

- **[P2] 流式回答可能永远停在「正在思考」** —— 连接没断、也没有任何事件，
  前端没有自己的超时，只能干等。
  修法：加静默看门狗 —— 90 秒内没收到 token / tool_start / tool_end 就主动中止，
  提示「模型 90 秒没有返回任何内容，已自动停止」。`3ffa9f3`

- **[P2] 扫描模型必然 401（用户没重新输入 key 时）** —— 设置页 GET 返回的是掩码占位
  `__MASKED__`，「扫描模型」把它当 Bearer 原样发出去，所有扫描都失败。
  限定：新用户首次配置时等效 P1 —— 此时没有「已知可用」的通道，
  也无从判断是 key 还是地址的问题，只能反复试。
  修法：出站前按 `base_url` 从库里取对应通道的真实密钥；
  用户填了新 key 才用新的，留空或掩码时回填。`6811894`

- **[P2] 地址少写 `http://`、本地模型填 `localhost` 都只能事后猜** ——
  保存时放行，直到扫描/测试时才收到一句看不懂的上游报错；
  后端在容器里时 `localhost` 指向容器自己，必然连不上。
  修法：保存时校验必须以 `http://` / `https://` 开头（422 + 明确提示）；
  前端识别 localhost / 127.0.0.1 时给出「容器内 localhost 是容器自己」的说明，
  并支持一键替换为 `host.docker.internal`。`6811894`

- **[P2] 连通性测试必然超时** —— 后端单请求超时 120 秒，前端 `apiFetch` 默认 60 秒。
  模型稍慢时后端还在等，前端已经报超时，用户看到的是「测试失败」，
  但服务端其实可能马上就成功了。
  修法：测试端点按预算重试（最多 2 次、总预算 100 秒），
  前端请求超时从默认 60 秒改为 150 秒，覆盖后端单请求 120 秒的上限。`6811894`

### 2026-05-16

- **[P2] 日期与主题调度在旧数据上崩溃** —— 迁移时 `themeScheduleRules`
  被 `undefined` 覆盖，切主题调度时报错。修法：迁移里做存在性判断。`5592c4d`

### 2026-05-11

- **[P2] 番茄钟配置被重置、待办提醒不触发** —— 用户改过的番茄钟配置被恢复成默认值；
  到点的待办不发提醒。修法：配置重置与提醒触发两处一并修正（该提交未留详细说明，
  以提交内容为准）。`304fb17`

### 2026-05-10

- **[P2] 文件夹多选筛选跨分页丢数据** —— 前端在当前页过滤，翻页后总数和实际不符。
  修法：筛选下移到后端（`category_ids` 参数）。`0df31ab`

---

## P3 轻微

### 2026-11-16

- **[P3] 13 个主题对比度不达标** —— 上一轮只修了默认主题，其余预设的弱化文字
  和强调色仍然低于 4.5:1。修法：按「保持色相饱和度、只调明度」逐个主题算到达标，
  深色主题往亮的方向调（第一版只会变暗，把深棕主题的 `--text-muted` 算成了纯黑）。
  结果：14 个主题 × 5 个关键色位，不达标项 0。`0f87cd0`

- **[P3] 工作台空白、聊天框空状态错位** —— 统一圆角/阴影/过渡时顺带修掉。`cd0f6dd`

- **[P3] AI 任务中心 header 统计被挤成竖排** —— 窄屏下统计数字逐字换行。
  修法：改三行布局，内容统一靠框左对齐。`15c9457` `9e6e0bf`

- **[P3] 背景音模式缺少 group 语义，读屏器读不出选中状态** ——
  修法：改用 `group` 语义 + `aria` 状态。`6990d92`

- **[P3] 学习轨迹页移动端布局溢出，待办空状态没有输入框** —— 修响应式与空状态。`38c83b6`

- **[P3] 设置页两个 LLM 卡片的输入框 id 重复** —— 两组 `label` 的 `htmlFor`
  指向同一个 id，点标签会跳到另一个卡片；读屏器也读错字段。
  修法：id 按通道生成（`ai-local-base` / `ai-external-key` 这种），label 一一对应。`6811894`

- **[P3] 密码框回显 `__MASKED__`** —— 设置页把后端返回的掩码占位直接显示在输入框里，
  用户以为那就是保存的密钥，容易误操作。
  修法：输入框留空 + placeholder 写「已保存，留空表示不修改」；
  保存时原样回传占位表示不修改，只有用户重新输入才覆盖。`6811894`
