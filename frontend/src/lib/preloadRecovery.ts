const PRELOAD_RELOAD_KEY = 'p2.preload-reload-at';
const PRELOAD_RELOAD_COOLDOWN_MS = 15000;

type SessionStorageLike = Pick<Storage, 'getItem' | 'setItem'>;

function defaultStorage(): SessionStorageLike | null {
  if (typeof window === 'undefined') return null;
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

/**
 * 动态 chunk 加载失败时只自动刷新一次，避免断网时无限刷新。
 * 冷却期内再次失败交给 AppErrorBoundary 展示可操作的重试界面。
 */
export function claimPreloadAutoReload(
  now = Date.now(),
  storage: SessionStorageLike | null = defaultStorage(),
): boolean {
  if (!storage) return false;
  try {
    const last = Number(storage.getItem(PRELOAD_RELOAD_KEY) || '0');
    if (Number.isFinite(last) && last > 0 && now - last < PRELOAD_RELOAD_COOLDOWN_MS) {
      return false;
    }
    storage.setItem(PRELOAD_RELOAD_KEY, String(now));
    return true;
  } catch {
    return false;
  }
}

export function installPreloadRecovery(): void {
  if (typeof window === 'undefined') return;
  window.addEventListener('vite:preloadError', (event) => {
    if (!claimPreloadAutoReload()) return;
    event.preventDefault();
    window.location.reload();
  });
}