import React, { Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { Header } from './Header';
import { Sidebar } from './Sidebar';
import { DesktopNav } from './DesktopNav';
import { useAuthStore, useUIStore, useAIStore } from '../../stores';
import { PAGES } from '../../config/pageRegistry';
import { useHashSync } from '../../hooks/useHashSync';
import { GlobalAmbientSoundController } from '../pomodoro/GlobalAmbientSoundController';
import { useIsMobile } from '../../hooks/useMediaQuery';
import { TodoReminderPopup } from './TodoReminderPopup';
import { IS_DESKTOP_CLIENT } from '../../lib/clientContext';
import { pageTitle } from '../../config/appMeta';

// 罕见路由和浮层按需加载：它们不应该出现在登录后首屏的请求瀑布里。
const LazyMarkdownNotesPage = React.lazy(() =>
  import('../mdnotes/MarkdownNotesPage').then((module) => ({ default: module.MarkdownNotesPage })),
);
const LazyAssetRegistryPage = React.lazy(() =>
  import('../settings/AssetRegistrySection').then((module) => ({ default: module.AssetRegistryPage })),
);
const LazyMobileLayout = React.lazy(() =>
  import('./MobileLayout').then((module) => ({ default: module.MobileLayout })),
);
const LazyAIChatPanel = React.lazy(() =>
  import('./AIChatPanel').then((module) => ({ default: module.AIChatPanel })),
);
const LazyFloatingChatDock = React.lazy(() =>
  import('./FloatingChatDock').then((module) => ({ default: module.FloatingChatDock })),
);

interface AppLayoutProps {
  storesReady?: boolean;
}

type PageDescriptor = (typeof PAGES)[number];

/**
 * 页面容器单独 memo。
 *
 * keep-alive 下，只要 AppLayout 因路由或 store 重渲染，所有已挂载页面都会跟着
 * 重渲染；视频站这类页面数据量很大，隐藏页重算一次就能卡住主线程。
 * 这里按 page 和 isActive 做浅比较：切页时只让离开/进入的两页重渲染，其余隐藏页保持不动。
 */
const PageContent = React.memo(function PageContent({ page }: { page: PageDescriptor }) {
  const Page = page.component;
  return (
    <Suspense
      fallback={
        <div className="py-10 text-center text-sm text-[var(--text-muted)]">
          正在载入页面...
        </div>
      }
    >
      <Page />
    </Suspense>
  );
});

const PagePane: React.FC<{ page: PageDescriptor; isActive: boolean }> = ({ page, isActive }) => (
  <div style={{ display: isActive ? undefined : 'none' }}>
    <PageContent page={page} />
  </div>
);

export const AppLayout: React.FC<AppLayoutProps> = ({ storesReady = true }) => {
  const { fontSize, compactMode } = useUIStore();
  const navPlacement = useUIStore((s) => s.navPlacement);
  const role = useAuthStore((s) => s.role);
  const chatOpen = useAIStore((s) => s.chatOpen);
  const isMobile = useIsMobile();
  const location = useLocation();
  useHashSync();

  // 聊天面板第一次打开后再挂载，首屏不下载它的 JS；关闭时保留实例，
  // 让面板的收合动画和未发送草稿都不丢。
  const [chatMounted, setChatMounted] = useState(false);
  useEffect(() => {
    if (chatOpen) setChatMounted(true);
  }, [chatOpen]);

  // 悬浮球是便利入口，不是首屏内容。等主界面完成第一帧后再挂载，
  // 但只等 350ms：chunk 只剩 7KB，拖太久用户会以为入口消失了。
  const [dockReady, setDockReady] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setDockReady(true), 350);
    return () => window.clearTimeout(timer);
  }, []);


  // 当前路由对应的页面；标了 dev 的加一条「施工中」提示。
  // 侧边栏的小圆点只有 1.5px，进到页面里再提示一次才说得清
  // 「这页的数据可能不完整」。
  const currentPage = PAGES.find((page) => {
    const expected = page.path === '' ? '/' : `/${page.path}`;
    return location.pathname === expected;
  });

  /* ── keep-alive：访问过的页面保持挂载 ──
   *
   * 原来用 <Routes> + <Route element={<Page />}>，切 tab 时组件被卸载，
   * 再切回来是全新实例：滚动位置归零、展开的面板收起、填了一半的表单清空。
   * 用起来像「每次点菜单都在刷新页面」。
   *
   * 现在只挂载「访问过的」页面，切走时 display:none 而不是销毁 DOM。
   * 不一次性挂 29 个页面（那会把全部 lazy chunk 都拉下来），
   * 而是访问一个加一个 —— 首次进入的开销和原来一样。
   * 最多保留最近使用的 8 个页面（LRU）：再老的页面切回时重新挂载，
   * 避免长时间使用后几十个页面的 DOM、定时器和订阅一直常驻内存。
   *
   * 副作用：保活页面的 setInterval / 事件订阅在隐藏后仍然活着。
   * 这是有意的 —— 计时器、任务轮询本来就应该跨页面继续跑，
   * 切走就停反而会让番茄钟中断。
   */
  const MAX_KEEP_ALIVE_PAGES = 8;
  const [mountedIds, setMountedIds] = useState<string[]>(() =>
    currentPage ? [currentPage.id] : []
  );
  const recentlyUsedRef = useRef<string[]>(currentPage ? [currentPage.id] : []);
  const mainRef = useRef<HTMLElement | null>(null);
  const scrollByPath = useRef<Record<string, number>>({});
  const activeKey = currentPage?.path ?? '';

  // 浏览器标签跟着版本和页面走，避免每个页面都停留在旧的工程代号。
  useEffect(() => {
    if (location.pathname === '/mdnotes-window') {
      document.title = pageTitle('笔记工作台');
    } else if (location.pathname === '/asset-registry') {
      document.title = pageTitle('配置资产版本库');
    } else {
      document.title = pageTitle(currentPage?.label);
    }
  }, [currentPage?.label, location.pathname]);

  useEffect(() => {
    if (!currentPage) return;
    const id = currentPage.id;
    const recent = [id, ...recentlyUsedRef.current.filter((pageId) => pageId !== id)];
    recentlyUsedRef.current = recent;
    setMountedIds((prev) => {
      const keep = new Set(recent.slice(0, MAX_KEEP_ALIVE_PAGES));
      const next = prev.filter((pageId) => keep.has(pageId));
      if (!next.includes(id)) next.push(id);
      return next.length === prev.length && next.every((pageId, i) => pageId === prev[i])
        ? prev
        : next;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentPage?.id]);

  // 离场时记下滚动位置，入场时恢复。
  // 用 useLayoutEffect：在浏览器绘制前设好 scrollTop，避免闪一下顶部再跳。
  useLayoutEffect(() => {
    const main = mainRef.current;
    if (!main) return;
    main.scrollTop = scrollByPath.current[activeKey] ?? 0;
    return () => {
      scrollByPath.current[activeKey] = main.scrollTop;
    };
  }, [activeKey]);

  // 笔记工作台「在新窗口打开」：独立窗口不带侧栏、顶栏和聊天面板，
  // 由页面自己的三栏撑满整个视口，方便在大屏上并排写作与预览。
  if (location.pathname === '/mdnotes-window') {
    return (
      <div className="h-screen w-screen overflow-hidden bg-[var(--bg-body)]">
        <Suspense fallback={<div className="flex h-full items-center justify-center text-sm text-[var(--text-muted)]">正在打开笔记工作台…</div>}>
          <LazyMarkdownNotesPage standalone />
        </Suspense>
      </div>
    );
  }

  // 设置里的“单独打开”入口：不挂侧边栏与聊天面板，直接给运维/管理员
  // 一个可全屏钉住的资产版本库页面。普通用户即使手动拼 hash 也进不来。
  if (location.pathname === '/asset-registry') {
    return (
      <div className="min-h-screen overflow-y-auto bg-[var(--bg-body)]">
        <div className="sticky top-0 z-20 flex items-center gap-3 border-b border-[var(--border-light)] bg-[var(--bg-elevated)]/95 px-4 py-2 backdrop-blur">
          <button
            type="button"
            onClick={() => { window.location.hash = '#/settings'; }}
            className="rounded-lg border border-[var(--border-light)] px-2.5 py-1 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-base)]"
          >
            ← 返回设置
          </button>
          <span className="text-xs font-medium text-[var(--text-primary)]">SiteYeb 配置资产版本库</span>
          <span className="ml-auto text-[10px] text-[var(--text-muted)]">独立页面 · /#/asset-registry</span>
        </div>
        {role === 'admin' ? (
          <Suspense fallback={<div className="px-4 py-12 text-center text-sm text-[var(--text-muted)]">正在载入资产版本库…</div>}>
            <LazyAssetRegistryPage />
          </Suspense>
        ) : (
          <div className="mx-auto max-w-md px-4 py-20 text-center">
            <div className="text-sm font-medium text-[var(--text-primary)]">仅管理员可访问</div>
            <div className="mt-1 text-xs text-[var(--text-secondary)]">配置资产版本库涉及运行时提示词与检索参数，普通账号只读页面不开放。</div>
          </div>
        )}
      </div>
    );
  }

  if (isMobile && !IS_DESKTOP_CLIENT) {
    return (
      <>
        <GlobalAmbientSoundController enabled={storesReady} />
        <TodoReminderPopup />
        <Suspense fallback={<div className="min-h-screen bg-[var(--bg-body)]" />}>
          <LazyMobileLayout />
        </Suspense>
      </>
    );
  }



  return (
    <div
      className="flex flex-col h-screen"
      data-font-size={fontSize}
      data-compact={compactMode ? 'true' : 'false'}
      data-client={IS_DESKTOP_CLIENT ? 'desktop-exe' : 'web'}
    >
      <GlobalAmbientSoundController enabled={storesReady} />
      <TodoReminderPopup />
      <div className="flex-1 m-1 md:m-2 wood-texture rounded-lg p-1 md:p-2 overflow-hidden flex flex-col">
        <div className="flex-1 paper-surface flex flex-col overflow-hidden">
          <Header />
          {navPlacement === 'top' && <DesktopNav />}
          <div className="app-content-row flex flex-1 overflow-hidden">
            {navPlacement === 'left' && <Sidebar />}
            <main ref={mainRef} className="app-main min-w-0 flex-1 overflow-y-auto">
              {!currentPage && <Navigate to="/" replace />}
              {mountedIds.map((id) => {
                const page = PAGES.find((p) => p.id === id);
                if (!page) return null;
                return <PagePane key={id} page={page} isActive={id === currentPage?.id} />;
              })}
            </main>
            {chatMounted && (
              <Suspense fallback={null}>
                <LazyAIChatPanel />
              </Suspense>
            )}
          </div>
        </div>
      </div>
      {dockReady && (
        <Suspense fallback={null}>
          <LazyFloatingChatDock />
        </Suspense>
      )}
    </div>
  );
};
