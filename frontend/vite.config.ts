import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { readFileSync } from 'node:fs'
import path from 'node:path'

// 版本号只从 package.json 读；构建戳按东八区时间生成，每次 npm run build 自动更新，也可用 VITE_BUILD_STAMP 覆盖。
const pkg = JSON.parse(readFileSync(path.resolve(__dirname, 'package.json'), 'utf8')) as { version: string }
const appVersion = pkg.version
const now = new Date()
const pad = (value: number) => String(value).padStart(2, '0')
const localBuildStamp = `${now.getFullYear()}.${pad(now.getMonth() + 1)}.${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}`
const buildStamp = (process.env.VITE_BUILD_STAMP || localBuildStamp).trim()

// 构建期产品形态；Dockerfile 用 VITE_APP_PROFILE 传入。
const appProfile = (process.env.VITE_APP_PROFILE || 'full').trim().toLowerCase()
const isLite = appProfile === 'lite'

// index.html 在 JS 执行前就要有正确标题和版本号，避免首屏闪一下旧版本或 Media。
const appProfileHtmlPlugin = {
  name: 'p2-app-profile-html',
  transformIndexHtml(html: string) {
    let out = html
      .replaceAll('__APP_VERSION__', appVersion)
      .replaceAll('__APP_BUILD__', buildStamp)
    if (isLite) {
      out = out
        .replaceAll(`P2 ${appVersion} Media`, `P2 ${appVersion} Lite`)
        .replace(
          '待办、日历、笔记、视频浏览、学习路径与 AI Agent。转写已迁移到独立控制台。',
          '待办、日历、笔记、面试题学习与 AI Agent。视频与转写不在本版本。',
        )
    }
    return out
  },
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), appProfileHtmlPlugin],
  define: {
    __APP_VERSION__: JSON.stringify(appVersion),
    __APP_BUILD_STAMP__: JSON.stringify(buildStamp),
  },
  resolve: {
    alias: {
      '@configs': path.resolve(__dirname, '../configs'),
    },
  },
  server: {
    host: '0.0.0.0',
    // 端口规则：<服务前缀><两位项目号>。P2 的 Web 入口是 12302；
    // dev 取 12322（= 12302 + 20，沿用旧 11102→11122 的 +20 惯例），
    // 代理仍打到生产入口 12302（同源，不触发 CORS）
    port: 12322,
    strictPort: false,
    // configs/ 是 frontend 的同级目录，提示词等运行时配置从这里读取。
    fs: { allow: [path.resolve(__dirname, '..')] },
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:12302',
        changeOrigin: true,
      },
    },
  },
  build: {
    // 必须清空：之前是 false，导致每次构建只新增不删除旧 chunk。
    // 累积下来 dist/assets 里堆了 839 个文件（同名页面 44 个 hash 版本），
    // 镜像 71MB，而首页实际只引用 17 个 js。
    // public/ 里的 favicon / icons / sounds 会被自动重新复制，不受影响。
    emptyOutDir: true,
    rolldownOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined;
          if (id.includes('/react') || id.includes('\\react') || id.includes('react-router-dom')) return 'react';
          if (id.includes('zustand') || id.includes('dexie')) return 'state';
          return 'vendor';
        },
      },
    },
  },
})
