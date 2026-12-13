import { useEffect, useState } from 'react';
import { AppLayout } from './components/layout';
import { initNotesSync } from './stores/notesStore';
import { bootstrapLocalToRemote } from './lib/idbStorage';
import { useAuthStore } from './stores/authStore';
import { useNotificationStore } from './stores/notificationStore';
import { useScheduleStore } from './stores/scheduleStore';
import { useCalendarStore } from './stores/calendarStore';
import { useRehydrateStores } from './hooks/useRehydrateStores';
import { useThemeScheduler } from './hooks/useThemeScheduler';
import { useCrossModuleSync } from './hooks/useCrossModuleSync';

// 插件只在登录后注册。放在这里而不是 App.tsx，登录页就不用下载 30+ 个插件模块。
import { registerAllPlugins } from './plugins';
registerAllPlugins();

function WelcomeScreen({ username, onDone }: { username: string; onDone: () => void }) {
  useEffect(() => {
    const timer = window.setTimeout(onDone, 100);
    return () => window.clearTimeout(timer);
  }, [onDone]);

  const hour = new Date().getHours();
  const greeting = hour < 6 ? '夜深了' : hour < 12 ? '早上好' : hour < 18 ? '下午好' : '晚上好';

  return (
    <div className="flex min-h-screen items-center justify-center" style={{ background: 'var(--bg-body)' }}>
      <div className="text-center animate-pulse">
        <h1 className="mb-2 text-2xl font-semibold" style={{ color: 'var(--text-primary)' }}>P2 办公系统</h1>
        <p className="text-lg" style={{ color: 'var(--text-secondary)' }}>{greeting}，{username}</p>
        <p className="mt-1 text-sm" style={{ color: 'var(--text-muted)' }}>正在加载你的工作台...</p>
      </div>
    </div>
  );
}

function BootScreen({ username, label = '正在准备工作台' }: { username: string; label?: string }) {
  return (
    <div className="flex min-h-screen items-center justify-center" style={{ background: 'var(--bg-body)' }}>
      <div className="text-center">
        <div className="mx-auto mb-4 h-10 w-10 animate-pulse rounded-xl border border-[var(--border-light)] bg-[var(--accent-bg)]" />
        <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>{label}</p>
        <p className="mt-1 text-xs" style={{ color: 'var(--text-muted)' }}>{username}，正在同步本地数据…</p>
      </div>
    </div>
  );
}

export function AppAuthenticated({ username }: { username: string }) {
  const [showWelcome, setShowWelcome] = useState(false);
  const [ready, setReady] = useState(false);

  // Rehydrate all stores with user-prefixed keys after login.
  const storesReady = useRehydrateStores(username);

  useEffect(() => {
    if (!storesReady) return;
    void (async () => {
      await bootstrapLocalToRemote();
      initNotesSync();
    })();
  }, [storesReady]);

  useThemeScheduler(storesReady);
  useCrossModuleSync(storesReady);

  useEffect(() => {
    if (!storesReady) return;
    void useScheduleStore.getState().loadItems();
    void useCalendarStore.getState().loadEvents();
  }, [storesReady]);

  useEffect(() => {
    if (!storesReady) return;
    queueMicrotask(() => {
      setShowWelcome(true);
      setReady(false);
    });
  }, [storesReady]);

  useEffect(() => {
    const onExpired = () => {
      useNotificationStore.getState().addNotification({
        type: 'system',
        title: '登录已过期',
        message: '你的登录状态已失效，请重新登录',
      });
      void useAuthStore.getState().logout();
    };
    window.addEventListener('auth:expired', onExpired);
    return () => window.removeEventListener('auth:expired', onExpired);
  }, []);

  if (!storesReady) return <BootScreen username={username} />;
  if (showWelcome) {
    return (
      <WelcomeScreen
        username={username}
        onDone={() => {
          setShowWelcome(false);
          setReady(true);
        }}
      />
    );
  }
  if (!ready) return <BootScreen username={username} label="正在进入工作台" />;

  return <AppLayout storesReady={storesReady} />;
}
