# P2 版本号规则

> 状态：现行（2026-12-16 起）

## 唯一事实源

- 产品版本号只写在 `frontend/package.json` 的 `version` 字段。
- `frontend/src/config/appMeta.ts` 直接读取它，派生 `APP_VERSION`、`APP_VERSION_LABEL` 与页面标题。
- `frontend/index.html` 只保留 `__APP_VERSION__` / `__APP_BUILD__` 占位符，构建时由 `frontend/vite.config.ts` 替换。
- 构建戳 `APP_BUILD` 在每次 `npm run build` 时按本机/容器本地时间生成 `YYYY.MM.DD-HHmm`，也可用环境变量 `VITE_BUILD_STAMP` 指定；因此即使版本号暂时不变，每次重新构建的可见版本信息也会更新。
- 不要修改 `pluginVersions.ts` 来改产品版本：那里是页面插件的内部台账，和产品版本是两套东西。

## 什么时候怎么升

按语义化版本 `主.次.修`：

| 变化类型 | 示例 | 升级位 |
|---|---|---|
| 产品线/架构级拆分 | 7.2 主站/转写拆分、Lite profile | `主` 或 `次` |
| 新增完整功能模块 | 面试安排 + 复盘助手、AI 面试计划、生成历史与日志、资料档案、面试助手读屏/知识库接入 | `次`（7.5.x → 7.6.0） |
| 修复、文案、样式或小调整 | 超时放宽、表单校验、文案修订 | `修`（7.3.0 → 7.3.1） |

## 发布流程

1. 在 `frontend/` 执行 `npm version patch --no-git-tag-version` 或 `npm version minor --no-git-tag-version`（当前是 `patch` 升到 `7.6.1`）。
2. 在 `CHANGELOG.md` 顶部记录这一版用户能感知到的变化。
3. 运行前端测试与 `npm run build`，确认构建产物里的版本和构建戳已更新。
4. 重建前端容器后，页面三处会同步显示：登录页左上角 `v<版本>` + `BUILD <构建戳>`、登录后顶栏左上角 `v<版本>`、浏览器标签标题 `P2 <版本> <Media|Lite>`。

## 当前口径

- 当前版本：`7.6.1`（2026-12-16：桌面端 P2M Desktop 1.0.1 刷新/断网白屏修复——F5/Ctrl+R 安全刷新、离线页自动重连、`will-navigate`/延迟加载/`did-finish-load` 三处根因；前端 `AppErrorBoundary` + `vite:preloadError` 单次自动恢复）。
- 上一版本：`7.6.0`（2026-12-16：面试助手读屏与生成计划第 N 题定位；项目状态知识库工具 `get_project_status`、个人面试档案检索 `search_my_interview_archives`；面试页上下文上限 2200→12000 字、面试页意图兜底；面试教练能力包 1.2.0）。
- 上一版本：`7.4.0`（2026-12-16：面试计划/JD 生成历史、持久化生成日志（`interview_plan_job_logs`）、历史复用/删除、超时收敛回 900s/20min）。
- 上一版本：`7.3.1`（2026-12-16：面试计划实时流式输出、本地长任务稳定完成、窄栏统一 `PageTitle` 修复）。
- 上一功能版本：`7.3.0`（面试安排 + 复盘助手，2026-12-16）。
- 登录页左上角版本徽标字号 11px、accent 前景与浅色描边；底部构建信息字号 10px（窄屏 9px），不再使用 8–9px 低对比文字。