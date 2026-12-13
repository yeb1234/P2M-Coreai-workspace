import { useEffect, lazy, Suspense } from 'react';
import { HashRouter } from 'react-router-dom';
import { AuthPage } from './components/auth/AuthPage';
import { useAuthStore } from './stores/authStore';
import { useApplyStoredTheme } from './hooks/useApplyStoredTheme';
import { useLoginTheme } from './hooks/useLoginTheme';

// 登录页不加载工作台的任何 store、插件和外壳。
// 真正的已登录应用拆到独立 chunk，登录页只保留 AuthPage + authStore。
const AppAuthenticated = lazy(() =>
  import('./AppAuthenticated').then((module) => ({ default: module.AppAuthenticated })),
);

function AppShellFallback({ username }: { username: string }) {
  return (
    <div className="flex min-h-screen items-center justify-center" style={{ background: 'var(--bg-body)' }}>
      <div className="text-center">
        <div className="mx-auto mb-4 h-10 w-10 animate-pulse rounded-xl border border-[var(--border-light)] bg-[var(--accent-bg)]" />
        <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>正在进入工作台</p>
        <p className="mt-1 text-xs" style={{ color: 'var(--text-muted)' }}>{username}，正在准备工作台…</p>
      </div>
    </div>
  );
}

function App() {
  const currentUser = useAuthStore((state) => state.currentUser);
  const initialized = useAuthStore((state) => state.initialized);
  const init = useAuthStore((state) => state.init);

  useEffect(() => {
    init();
  }, [init]);

  // 登录页也要尊重用户上次保存的主题；这里只依赖 uiStore，不拉业务 store。
  useApplyStoredTheme(initialized);
  useLoginTheme(initialized, !currentUser);

  if (!initialized) return null;

  return (
    <HashRouter>
      {!currentUser ? (
        <AuthPage />
      ) : (
        <Suspense fallback={<AppShellFallback username={currentUser} />}>
          <AppAuthenticated username={currentUser} />
        </Suspense>
      )}
    </HashRouter>
  );
}

export default App;
