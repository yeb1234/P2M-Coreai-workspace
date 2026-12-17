# P2 版本号规则

> 状态：现行（2026-12-17 校对发布流程；后端统一版本口径 `app/core/versions.py`）

## 唯一事实源

- 产品版本号只写在 `frontend/package.json` 的 `version` 字段。
- `frontend/src/config/appMeta.ts` 直接读取它，派生 `APP_VERSION`、`APP_VERSION_LABEL` 与页面标题。
- `frontend/index.html` 只保留 `__APP_VERSION__` / `__APP_BUILD__` 占位符，构建时由 `frontend/vite.config.ts` 替换。
- 构建戳 `APP_BUILD` 在每次 `npm run build` 时按本机/容器本地时间生成 `YYYY.MM.DD-HHmm`，也可用环境变量 `VITE_BUILD_STAMP` 指定；因此即使版本号暂时不变，每次重新构建的可见版本信息也会更新。
- 不要修改 `pluginVersions.ts` 来改产品版本：那里是页面插件的内部台账，和产品版本是两套东西。

## 后端版本口径（`app/core/versions.py`）

产品版本号仍以 `frontend/package.json` 为唯一事实源，但后端不再各自写死 `7.x.x`，统一从 `app/core/versions.py` 读取：

- `app_version()`：优先环境变量 `P2_APP_VERSION` / `APP_VERSION`；其次读仓库内 `frontend/package.json`；容器内没有该文件时回退 `FALLBACK_APP_VERSION`。
- `FALLBACK_APP_VERSION` 必须与 `frontend/package.json` 的 `version` 保持一致；`backend/tests/test_interview_generation_cache.py` 有防漂移断言，升级产品版本时两处一起改。
- FastAPI `title/version`、`/health`、`/api/ops/health` 均使用 `app_version()`；`/api/admin/versions` 返回 `version_payload()`。

同时集中管理的非产品版本（改动对应逻辑或结构时必须同步升级）：

| 常量 | 当前值 | 管什么 |
|---|---|---|
| `API_CACHE_SCHEMA_VERSION` | `v1` | `api_cache` 响应缓存 key 结构 |
| `OBJECT_CACHE_SCHEMA_VERSION` | `v1` | `cache_store` 对象缓存 key 结构 |
| `EVENT_LOG_SCHEMA_VERSION` | `v1` | `system_event_logs` 行结构 |
| `JOB_LOG_SCHEMA_VERSION` | `v1` | `interview_plan_job_logs` 事件结构 |
| `INTERVIEW_PLAN_PROMPT_VERSION` | `ip-plan-2026.12.17.5` | 面试计划提示词 / 输入口径（含超全学习版出题路线顺序、停点续写、同层避重与跨层加深、2–6 条灵活追问、JSON 双引号约束） |
| `INTERVIEW_JD_PROMPT_VERSION` | `ip-jd-2026.12.16.2` | JD 提示词 / 输入口径 |
| `INTERVIEW_RESULT_SCHEMA_VERSION` | `1` | 出题结果结构 |

出题缓存 key 会同时带上提示词、结果结构、题库数据版本（`interview_library.data_version()`）与模型路由指纹；其中任意一项变化都会使旧缓存自然失效，不需要手动删缓存。详见 `docs/architecture/2026-12-16-cache-version-logging.md`。

## 什么时候怎么升

按语义化版本 `主.次.修`：

| 变化类型 | 示例 | 升级位 |
|---|---|---|
| 产品线/架构级拆分 | 7.2 主站/转写拆分、Lite profile | `主` 或 `次` |
| 新增完整功能模块 | 面试安排 + 复盘助手、AI 面试计划、生成历史与日志、资料档案、面试助手读屏/知识库接入 | `次`（7.5.x → 7.6.0） |
| 修复、文案、样式或小调整 | 超时放宽、表单校验、文案修订 | `修`（7.3.0 → 7.3.1） |

## 发布流程

1. 在 `frontend/` 执行 `npm version patch --no-git-tag-version`（修复/性能/文案）或 `npm version minor --no-git-tag-version`（新功能模块）；以当前版本号为起点。
2. 同步修改 `backend/app/core/versions.py` 的 `FALLBACK_APP_VERSION`，运行 `backend/tests/test_interview_generation_cache.py` 的版本防漂移断言。
3. 在 `CHANGELOG.md` 顶部记录这一版用户能感知到的变化，并同步 `docs/guides/versioning.md` 的「当前口径」。
4. 运行前端测试与 `npm run build`，确认构建产物里的版本和构建戳已更新；后端跑相关定向测试与 `python -m compileall app`。
5. 重建后端镜像并重启 `backend / worker / interview-worker`；若前端有改动，确认 nginx 挂载的 `frontend/dist` 已更新。
6. 核对 `/health` 返回新版本号、登录页 `v<版本>` + `BUILD <构建戳>`、登录后顶栏版本与浏览器标题 `P2 <版本> <Media|Lite>`。
7. 纯文档/目录整理且未改运行代码与版本常量时，不强行升版本号；在提交说明和文档校对记录写明「docs-only」即可。

## 当前口径

- 当前版本：`7.7.7`（2026-12-17：新增「本地大模型与端侧部署」完整学习题库——36 题 / 7 模块（`FULL-LLM-1001..1036`），四套完整版共 295 题，静态题库总量 723 题；第一题为开放式开源模型与硬件门槛问题，硬件题不考具体 SKU 参数，覆盖 NVIDIA CUDA/微调/DGX Spark 生态与 FDE 交付；计划页新增第四张完整版卡片，题库页按四类动态汇总；详见 `docs/interview/2026-12-16-interview-plan-ai.md` 第二十七节）。
- 上一版本：`7.7.6`（2026-12-17：三类完整版学习题库重做——常规 Agent 开发 93 题 / 常规 Agent FDE 80 题 / 制造业 FDE 86 题，共 259 题，静态题库总量 687 题；按模块 → 难度 → 逻辑依赖重排路线，替换 23 道近似重复题，前端题量改为 `FULL_BANK_COUNTS` 动态读取；详见 `docs/interview/2026-12-16-interview-plan-ai.md` 第二十六节）。
- 上一版本：`7.7.5`（2026-12-17：出题路线递进与灵活追问——超全学习版与外部分段按「考察项目 → 难度 → 逻辑依赖」综合排序，`coveragePlan` 作为带难度的顺序路线图，续写从上一批停点继续深挖并区分同层避重与跨层加深；追问放宽为 2–6 条按深度灵活决定；提示词版本升至 `ip-plan-2026.12.17.5`；详见 `docs/interview/2026-12-16-interview-plan-ai.md`）。
- 上一版本：`7.7.4`（2026-12-17：超全学习版解除 48 题隐性上限——本地/外部统一每批约 10 题、最多 16 批 / 160 题保护上限；每批带 `coveredTopics` 与全量已生成题干，单批 JSON 抖动只重试当前批；任务日志记录分批进度；实时预览明确只是尾部缓存，不是结果截断；提示词版本升至 `ip-plan-2026.12.17.4`；详见 `docs/interview/2026-12-16-interview-plan-ai.md`）。
- 上一版本：`7.7.3`（2026-12-17：继续收口性能热点——keep-alive 最近 8 页 LRU 上限、旧会话标题批量回填、回答后补充视频引用 rerank 加单次/短超时预算且失败保留 RRF 不降 LLM；详见 `docs/quality/PERFORMANCE.md`）。
- 再上一版本：`7.7.2`（2026-12-17：全量性能审计与低风险热点修复——聊天历史去掉多余 COUNT 查询、会话摘要压缩移出 SSE/同步响应收尾路径并后台执行、流式会话预落库改线程池、历史消息跳过已存视频提及的重复回表查询；面试页书库/知识库/题目抽屉拆为按需加载 chunk；详见 `docs/quality/PERFORMANCE.md`）。
- 再上一版本：`7.7.1`（2026-12-17：出题提示词优化——外部分段后半段强制避让前半段主题并输出 `coveredTopics` 供续写；统一题干 60–80 字、主问只问一个核心问题、多个小问拆成 `followUps`；归一化对过长多问号题干做轻量拆分兜底；提示词版本升至 `ip-plan-2026.12.17.3`）。
- 再上一版本：`7.6.1`（2026-12-16：桌面端 P2M Desktop 1.0.1 刷新/断网白屏修复——F5/Ctrl+R 安全刷新、离线页自动重连、`will-navigate`/延迟加载/`did-finish-load` 三处根因；前端 `AppErrorBoundary` + `vite:preloadError` 单次自动恢复）。
- 再上一版本：`7.6.0`（2026-12-16：面试助手读屏与生成计划第 N 题定位；项目状态知识库工具 `get_project_status`、个人面试档案检索 `search_my_interview_archives`；面试页上下文上限 2200→12000 字、面试页意图兜底；面试教练能力包 1.2.0）。
- 上一版本：`7.4.0`（2026-12-16：面试计划/JD 生成历史、持久化生成日志（`interview_plan_job_logs`）、历史复用/删除、超时收敛回 900s/20min）。
- 上一版本：`7.3.1`（2026-12-16：面试计划实时流式输出、本地长任务稳定完成、窄栏统一 `PageTitle` 修复）。
- 上一功能版本：`7.3.0`（面试安排 + 复盘助手，2026-12-16）。
- 登录页左上角版本徽标字号 11px、accent 前景与浅色描边；底部构建信息字号 10px（窄屏 9px），不再使用 8–9px 低对比文字。