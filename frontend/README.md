# Frontend（React 19 + Vite 8 + TypeScript）

> 状态：现行（最后校对 2026-12-17）

P2 浏览器端单页应用，默认由 nginx 托管 `frontend/dist`，`/api` 同源反代到后端；开发模式用 Vite（`12322`，代理到 `127.0.0.1:12302`）。

## 目录

```text
frontend/
├── src/
│   ├── components/       35 个业务域组件目录（interview、layout、video、settings 等）
│   ├── config/           pageRegistry.tsx（33 个注册页面）、功能开关、appMeta.ts 版本元信息
│   ├── data/             面试题库/知识库/项目档案等静态数据（与 backend/app/data 保持同步）
│   ├── hooks/            14 个 use* hook + index.ts
│   ├── lib/              API 客户端、SSE、导入导出、主题、存储与恢复工具
│   ├── plugins/          5 个 dashboard 插件与注册表
│   ├── stores/           15 个 Zustand store
│   ├── types/            TypeScript 类型
│   ├── interview-lite/   面试 Lite 独立入口（工作区进行中，未入库）
│   └── __tests__/        61 个 Vitest 测试文件
├── tests/contracts/      契约回归（1 个文件）
├── tests/e2e/            Playwright 规格与快照（4 个 spec）
├── public/               静态资源、题库书 JSON、环境音
└── dist/                 构建产物（gitignored，nginx 挂载）
```

## 常用命令

```bash
npm install
npm run dev          # Vite dev，端口 12322
npm run test         # Vitest 单测 + 契约回归
npm run lint         # ESLint
npm run build        # tsc -b && vite build，产物在 dist/
npm run test:e2e     # Playwright（需要已启动服务/约定环境）
```

## 约定

- 版本号只改 `package.json` 的 `version`；页面版本与标题由 `src/config/appMeta.ts` 读取，构建时由 `vite.config.ts` 注入。规则见 [docs/guides/versioning.md](../docs/guides/versioning.md)。
- 大型页面按需拆包：`InterviewPage` 中的书库、知识库、题目抽屉已用 `React.lazy` 拆分，新增大页面沿用。
- 应用布局对访问过的页面做 keep-alive，最多保留最近 8 页（LRU）；超限页面卸载，切回时重新挂载。
- 服务端数据走 `lib/*Api.ts`，跨页面 UI/会话状态走 Zustand；本地持久化使用 IndexedDB/Dexie 与按用户隔离的 storage 工具。
- 测试基线（2026-12-17）：62 个测试文件 / 479 个用例通过，构建通过；E2E 4 个 spec 本轮未重跑。详细口径见 [docs/guides/testing-workflow.md](../docs/guides/testing-workflow.md)。
- 文档与目录规则见 [docs/architecture/project-structure.md](../docs/architecture/project-structure.md)。