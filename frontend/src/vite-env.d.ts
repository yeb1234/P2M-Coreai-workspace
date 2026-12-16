/// <reference types="vite/client" />

// 由 vite.config.ts / vitest.config.ts 从 frontend/package.json 注入，页面与测试共用同一来源。
declare const __APP_VERSION__: string;
declare const __APP_BUILD_STAMP__: string | undefined;