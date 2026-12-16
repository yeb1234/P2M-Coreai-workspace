# 灵境项目测试流程指南

> 状态：部分现行（最后校对 2026-12-17）。命令与流程仍成立；第 0 节、3.1、3.3 已换成 2026-12-16 的测试盘点与实测基线，12-17 追加 `test_upstream_rate_limit.py` 14 例（后端 35 个测试文件，全量未重跑），历史 11-20 数字仅作对照。

本文档记录项目推荐的测试方法与执行流程，覆盖从代码修改到上线前的完整验证链路。

## 0. 测试盘点（2026-12-16 实测基线，不凑数）

| 层 | 位置 | 数量与口径 | 形态 |
|---|---|---|---|
| 前端单元/组件 | `frontend/src/__tests__/` | **60** 个 `.test.ts` / `.test.tsx` | Vitest + jsdom；覆盖 store、工具函数、关键组件与页面交互 |
| 前端契约回归 | `frontend/tests/contracts/` | **1** 个 `.test.ts` | Vitest，`vitest.config.ts` 的 `include` 同时覆盖 `src/**/*.test.ts(x)` 与 `tests/contracts/**/*.test.ts` |
| 前端合计 | `src/__tests__` + `tests/contracts` | **61 个文件 / 463 个用例** | 2026-12-16 `npx vitest run` 全通过（v7.6.1），含 `interviewPlanQueue.test.tsx`（队列轮询/刷新恢复/流式预览/历史/日志/删除/复用/资料档案保存载入删除）、`interviewScheduleTab.test.tsx`（面试安排/复盘 3 例）、`assistantPageContext.test.ts` / `chatIntent.test.ts` 的生成计划题号定位与「第N题」意图断言，以及新增 `appErrorBoundary.test.tsx`（4 例：错误边界兜底与预加载自动刷新冷却） |
| 前端 E2E | `frontend/tests/e2e/` | **4 个 spec 文件**（`ai-job-batch-preview` / `layout` / `playlist-resize` / `real-backend-smoke`） | Playwright，3 个 Chromium 项目；2026-12-16 本轮未重跑，历史结果见 `docs/demo/evaluation.md` |
| 后端单元/路由 | `backend/tests/` | **35** 个 `test_*.py` 文件 | 2026-12-16 隔离测试库（`p2learning_test` + Redis DB 1）基线 **191 passed，2 skipped**（v7.6.1 前 33 文件）；`d5de91f` 新增 `test_interview_generation_cache.py` 9 例（缓存 / 指纹 / 退额度 / 事件日志 / 版本 / 管理路由），定向回归 85 项通过；2026-12-17 新增 `test_upstream_rate_limit.py` 14 例（RPM/TPM 窗口、429 原因分类与 `Retry-After`、jitter 边界、共享冷却、embedding/rerank 重试与 4xx 不重试），14 项通过；全量未重跑 |
| 后端在线校验脚本 | `backend/scripts/verify_fixes.py` | 1 个 | 起容器后用 `urllib` 打本机 API 的针对性校验脚本，**不是** pytest 套件 |
| 手动多账号脚本 | `backend/scripts/test_multi_user.py` | 1 个 | 手动脚本，不在自动测试链路里 |

**覆盖缺口（如实写）**：

- 后端已开始有 API 级路由用例：`tests/test_interview_plan_jobs.py` 用 FastAPI 路由直接断言 202 提交、`latest`、按用户隔离（用户 2 查用户 1 得 404）与非法参数 422；`tests/test_interview_schedules.py` 覆盖面试安排 CRUD、周历联动、复盘与跨用户 404/非法参数 422；但多数后端测试仍是 service 直连，尚未全量覆盖每个端点的鉴权与越权。
- 前端 E2E 有 4 个 spec，但尚未覆盖所有关键路径（尤其 AI 面试计划后台任务的真实浏览器链路本轮用内置浏览器手工验收）。
- 后端 `pytest` 只在开发 venv 里安装，运行镜像不带 pytest；测试需要隔离的 Postgres / Redis 测试环境（见 3.3）。

---

## 1. 快速验证（每次代码修改后必做）

### 1.1 TypeScript 编译检查

```bash
npx tsc --noEmit
```

- **用途**：在不生成产物的情况下，全量检查类型错误
- **耗时**：约 5-15 秒
- **适用场景**：修改 TS/TSX 文件后立刻执行，确保无类型错误
- **零配置**：直接读取 `tsconfig.json`，无需额外参数

**常见修复场景**：
- 新增 store 方法后未导出类型
- 组件 props 变更后调用方未同步
- 第三方库升级后 API 变更

### 1.2 ESLint 代码规范检查

```bash
npm run lint
```

- **用途**：检查代码风格、潜在 bug（如未使用的变量、hooks 依赖缺失）
- **配置**：基于 `@eslint/js` + `typescript-eslint` + `eslint-plugin-react-hooks`
- **目标**：保持 `0 errors, 0 warnings`

---

## 2. 视觉与功能验证（UI 改动后必做）

### 2.1 本地开发服务器验证

```bash
npm run dev
```

- dev 端口 `12322`（代理打到 `127.0.0.1:12302`，同源不触发 CORS）；浏览器打开 `http://127.0.0.1:12322` 对应页面，手动验证交互效果
- 重点检查项：
  - 布局是否错位、溢出
  - 主题色（深色/浅色模式）是否正确
  - 响应式断点是否正常
  - 表单提交、弹窗开关等交互是否流畅

### 2.2 关键路径检查清单

| 模块 | 检查点 |
|------|--------|
| 日历 | 切换周/月视图、新建/编辑事件、拖拽调整时间 |
| 待办 | 新增 todo、切换完成状态、筛选、优先级颜色 |
| 笔记 | Enter/Alt+Enter 行为、保存、标签筛选 |
| AI 设置 | 模型切换、提示词模板编辑/切换/重置 |
| 主题 | 深色模式切换、自定义主题导入导出 |

---

## 3. 自动化测试（预提交/CI 阶段）

### 3.1 单元测试（Vitest）

```bash
# 单次运行
npm run test

# 监听模式（开发时）
npm run test:watch
```

- **框架**：Vitest + jsdom + `@testing-library/react`
- **覆盖范围**：工具函数、store 逻辑、组件渲染
- **策略**：核心工具函数必须覆盖，UI 组件以关键交互为主
- **盘点**：`src/__tests__/` 60 个文件 + `tests/contracts/` 1 个，合计 61 个文件、463 个用例（2026-12-16 v7.6.1 口径）；口径与清单见第 0 节

### 3.2 E2E 测试（Playwright）

```bash
npm run test:e2e
```

- **框架**：Playwright，`testDir: ./tests/e2e`，`baseURL: http://127.0.0.1:12322`（webServer 起 dev 服务，复用已有实例）
- **覆盖范围**：完整用户流程（登录 → 操作 → 断言）
- **运行环境**：仅 Chromium 三个项目——桌面 1440×900、窄屏 1024×768、Pixel 7 移动；**未配** Firefox/WebKit
- **盘点**：`tests/e2e/` 目前只有 1 条规格，不覆盖全部关键路径
- **2026-11-16 实测**：桌面项目 **26 passed / 1 skipped**（14.8s）；三个项目合计 **50 passed / 31 skipped / 0 failed**（25.8s）；明细见 `docs/demo/evaluation.md`
- **注意**：E2E 走 mock API，不证明真实后端链路；注册关闭后，`prepareApp` 用 `p2m-auth-user-id` 注入登录态，不再依赖“去注册”；3 条桌面专用日历场景在窄屏/移动显式跳过

### 3.3 后端测试

```bash
# 宿主机开发 venv（运行镜像没装 pytest）
cd backend
python -m pytest tests -q
# Windows 本机：backend\.venv311\Scripts\python.exe -m pytest tests -q
```

- **现状（2026-12-16）**：34 个 `test_*.py`。v7.6.0 全量基线为 191 passed / 2 skipped（33 文件）；`d5de91f` 新增 `test_interview_generation_cache.py` 9 例，覆盖 `cache_store` 读写 / TTL / 统计 / 超限、出题指纹规范化与用户 / 路由 / 提示词版本隔离、提交缓存命中不扣额度不入队并自动归档、worker 缓存命中退额度且不调用模型、版本与 `package.json` 防漂移、事件日志脱敏与落库、管理端 `/api/admin/versions` 与 `/event-logs`、运行时设置快照读取。本轮定向回归 85 项通过（`test_interview_plan_jobs.py` / `test_interview_library.py` / `test_api_cache.py` 33 项 + 档案 / 安排 / 计划 / 助手上下文 / 管理健康 / ops / LLM 缓存 / 检索缓存 / 记忆缓存 43 项 + 新文件 9 项），全量套件本轮未重跑。其他覆盖：`test_interview_assistant_context.py` 覆盖面试页有效意图与 12000 字上下文、项目状态/题库真实状态注入、个人档案按用户隔离；`test_interview_archives.py` 覆盖资料档案手动保存/去重/筛选/详情/删除/用户隔离/校验/后台自动归档及删历史后档案保留。推荐用隔离测试库与 Redis DB，避免碰生产库：
  ```powershell
  # Windows PowerShell（仓库 backend 目录）
  $env:DATABASE_URL='postgresql+psycopg://p2user:p2user@127.0.0.1:12502/p2learning_test'
  $env:REDIS_URL='redis://127.0.0.1:12602/1'
  .\.venv311\Scripts\python.exe -m pytest -q
  ```
- **已覆盖的 API 级用例**：`test_interview_plan_jobs.py` 用 FastAPI 路由直接测 202 入队、同用户同类型去重、额度不足、跨用户 404、非法 kind 422；`test_interview_schedules.py` 覆盖面试安排新建/修改/取消/恢复与周历项复用、复盘 upsert、跨用户 404 与业务校验 422；但多数用例仍是 service 直连，在线校验仍需 `verify_fixes.py` 手动跑。
- `backend/scripts/run_unit_tests.py` 只覆盖 `unittest.TestCase` 和无 fixture 的裸函数，新增 fixture 用例后已不能作为全量入口，统一改用 pytest。

---

## 4. 构建验证（发布前必做）

```bash
npm run build
```

- **作用**：`tsc -b` + `vite build`，验证生产构建是否通过
- **检查项**：
  - 无 TypeScript 报错
  - 无 Rollup/Vite 构建错误
  - 产物目录 `dist/` 正常生成

---

## 5. 常见测试模式总结

### 5.1 修改组件后的标准流程

```
1. npx tsc --noEmit          → 确认类型正确
2. npm run lint               → 确认代码规范
3. npm run dev + 浏览器验证   → 确认视觉与交互
4. （如涉及核心逻辑）npm run test  → 确认单元测试通过
```

### 5.2 修改 store/类型后的标准流程

```
1. npx tsc --noEmit          → 全量类型检查
2. grep 搜索调用方            → 确认所有使用点已同步
3. 浏览器验证相关页面         → 确认运行时行为
```

### 5.3 添加新功能后的标准流程

```
1. npx tsc --noEmit
2. npm run lint
3. npm run build              → 确保生产构建通过
4. 浏览器手动验证所有新增交互
5. 补充对应测试用例（单元/E2E）
6. 更新项目文档或变更记录（`docs/`）
```

---

## 6. 调试技巧

### 6.1 定位类型错误

```bash
# 只看特定文件的错误
npx tsc --noEmit 2>&1 | grep "Calendar2Page"

# Windows PowerShell
npx tsc --noEmit 2>&1 | Select-String "Calendar2Page"
```

### 6.2 快速搜索代码影响范围

```bash
# 查找某个变量/方法的所有使用位置
grep -r "toggleStatus" src/ --include="*.ts" --include="*.tsx"
```

### 6.3 检查 store 导出

修改 store 后，确认 `src/stores/index.ts` 已正确导出新增内容：

```ts
export { useScheduleStore } from './scheduleStore';
export { useNotesStore } from './notesStore';
// 新增 store 需在此注册
```

---

## 7. 检查清单模板

提交 PR 前自查：

- [ ] `npx tsc --noEmit` 无错误
- [ ] `npm run lint` 无 error/warning
- [ ] 浏览器手动验证通过（如涉及 UI）
- [ ] `npm run build` 构建成功
- [ ] 相关文档已更新（README / CHANGELOG / `docs/`）
- [ ] 如需，补充了单元测试或 E2E 测试

---

*最后校对：2026-11-16*
