/**
 * E2E 专用入口（仅 Playwright / vite dev 使用，不参与生产构建）。
 *
 * 7.2 拆分后，转写控制台（TranscriberPage / VideoAiJobCenter）已从 Media 主站
 * 路由中移除，主站只保留只读视频浏览。为了用 e2e 锁住「继续未完成 / 全部重跑 /
 * 只失败」等批处理预览交互，这里单独挂一个测试入口供 Playwright 访问。
 * 生产 `vite build` 默认只打包 index.html，本入口不会进生产包。
 */
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import '../../../src/index.css';
import { TranscriberPage } from '../../../src/components/transcriber/TranscriberPage';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <div className="h-screen w-screen bg-[var(--bg-body)] text-[var(--text-primary)]">
      <TranscriberPage />
    </div>
  </StrictMode>,
);
