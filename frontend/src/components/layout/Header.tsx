import React, { useCallback, useState, useRef, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { Bell, Settings, Clock, LogOut, Bot, Palette, Star, Folder, Film, X, Check } from 'lucide-react';
import { usePomodoroStore, useScheduleStore, useUIStore, useNotificationStore, useAuthStore, useAIStore, useVideoStore } from '../../stores';
import { BUILT_IN_THEME_IDS, THEME_PRESETS, type ThemePreset } from '../../lib/themes';
import { NotificationPanel } from './NotificationPanel';
import { toLocalDateString } from '../../lib/date';
import { useClockNow } from '../../hooks/useClockNow';
import { IS_LITE } from '../../config/appProfile';
import { APP_BUILD, APP_VERSION, APP_VERSION_LABEL } from '../../config/appMeta';

const BUILT_IN_THEMES = THEME_PRESETS.filter((theme) => BUILT_IN_THEME_IDS.has(theme.id));
const CUSTOM_THEMES = THEME_PRESETS.filter((theme) => !BUILT_IN_THEME_IDS.has(theme.id));

function LiveClock({ active, onClick }: { active: boolean; onClick: () => void }) {
  const time = useClockNow();

  const h = String(time.getHours()).padStart(2, '0');
  const m = String(time.getMinutes()).padStart(2, '0');
  const s = String(time.getSeconds()).padStart(2, '0');
  const weekdays = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
  const month = time.getMonth() + 1;
  const day = time.getDate();

  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm transition-colors ${
        active
          ? 'bg-[var(--accent-bg)] text-[var(--accent)]'
          : 'text-[var(--text-secondary)] hover:bg-[var(--bg-accent)] hover:text-[var(--text-primary)]'
      }`}
      title="打开时间中心"
    >
      <Clock size={14} className="text-[var(--accent)]" />
      <span className="font-mono font-medium text-[var(--text-primary)]">{h}:{m}<span className="text-[var(--text-muted)]">:{s}</span></span>
      <span className="text-xs text-[var(--text-muted)]">{month}月{day}日 {weekdays[time.getDay()]}</span>
    </button>
  );
}

function ThemeSwatch({ theme, active, onSelect }: { theme: ThemePreset; active: boolean; onSelect: () => void }) {
  const vars = theme.vars;
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={active}
      title={`${theme.name} · ${theme.description}`}
      className={`theme-swatch ${active ? 'is-active' : ''}`}
    >
      <span
        className="theme-swatch__preview"
        style={{ backgroundColor: vars['--bg-body'] }}
      >
        <span
          className="theme-swatch__rail"
          style={{ backgroundColor: vars['--sidebar-bg'], borderColor: vars['--border-light'] }}
        />
        <span className="theme-swatch__canvas" style={{ backgroundColor: vars['--paper-bg'] }}>
          <span className="theme-swatch__bar" style={{ backgroundColor: vars['--header-bg'] }} />
          <span
            className="theme-swatch__card"
            style={{ backgroundColor: vars['--bg-card'], borderColor: vars['--border-light'] }}
          >
            <span className="theme-swatch__accent" style={{ backgroundColor: vars['--accent'] }} />
            <span className="theme-swatch__line" style={{ backgroundColor: vars['--text-primary'] }} />
            <span className="theme-swatch__line theme-swatch__line--short" style={{ backgroundColor: vars['--text-muted'] }} />
          </span>
        </span>
        {active && (
          <span className="theme-swatch__check" style={{ backgroundColor: vars['--accent'], color: vars['--bg-card'] }}>
            <Check size={9} strokeWidth={3} />
          </span>
        )}
      </span>
      <span className="theme-swatch__name">{theme.name}</span>
    </button>
  );
}

export const Header: React.FC = () => {
  const sessions = usePomodoroStore((s) => s.sessions);
  const items = useScheduleStore((s) => s.items);
  const setActiveView = useUIStore((s) => s.setActiveView);
  const activeView = useUIStore((s) => s.activeView);
  const toggleSettingsView = useUIStore((s) => s.toggleSettingsView);
  const notifications = useNotificationStore((s) => s.notifications);
  const currentUser = useAuthStore((s) => s.currentUser);
  const logout = useAuthStore((s) => s.logout);
  const chatOpen = useAIStore((s) => s.chatOpen);
  const toggleChat = useAIStore((s) => s.toggleChat);
  const themeId = useUIStore((s) => s.themeId);

  const [showNotifications, setShowNotifications] = useState(false);
  const [showThemePicker, setShowThemePicker] = useState(false);
  const themePickerRef = useRef<HTMLDivElement>(null);
  const themeButtonRef = useRef<HTMLButtonElement>(null);

  const [showFavorites, setShowFavorites] = useState(false);
  const favoritesRef = useRef<HTMLDivElement>(null);
  const favoritesButtonRef = useRef<HTMLButtonElement>(null);
  const favoriteCategoryIds = useVideoStore((s) => s.favoriteCategoryIds);
  const categoryTree = useVideoStore((s) => s.categoryTree);
  const loadFavoriteVideos = useVideoStore((s) => s.loadFavoriteVideos);
  const favoriteVideos = useVideoStore((s) => s.favoriteVideos);
  const favLoading = useVideoStore((s) => s.favLoading);
  const toggleFavorite = useVideoStore((s) => s.toggleFavorite);
  const toggleFavoriteCategory = useVideoStore((s) => s.toggleFavoriteCategory);

  // 点击外部关闭主题选择器
  useEffect(() => {
    if (!showThemePicker) return;
    const handler = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        themePickerRef.current &&
        !themePickerRef.current.contains(target) &&
        themeButtonRef.current &&
        !themeButtonRef.current.contains(target)
      ) {
        setShowThemePicker(false);
      }
    };
    const keyHandler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setShowThemePicker(false);
    };
    document.addEventListener('mousedown', handler);
    document.addEventListener('keydown', keyHandler);
    return () => {
      document.removeEventListener('mousedown', handler);
      document.removeEventListener('keydown', keyHandler);
    };
  }, [showThemePicker]);

  // 点击外部关闭收藏面板
  useEffect(() => {
    if (!showFavorites) return;
    const handler = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        favoritesRef.current &&
        !favoritesRef.current.contains(target) &&
        favoritesButtonRef.current &&
        !favoritesButtonRef.current.contains(target)
      ) {
        setShowFavorites(false);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [showFavorites]);

  // 打开收藏面板时加载收藏视频
  useEffect(() => {
    if (!showFavorites) return;
    void loadFavoriteVideos();
  }, [showFavorites, loadFavoriteVideos]);

  // Today stats
  const today = toLocalDateString(new Date());
  const todaySessions = Object.values(sessions || {}).filter(
    (s) => s.completed && toLocalDateString(s.startTime) === today
  );

  const pendingTodos = Object.values(items).filter(
    (item) => item.type === 'todo' && !item.deletedAt && item.status !== 'completed'
  ).length;

  const unreadCount = notifications.filter((n) => !n.read).length;

  const handleToggleSettings = useCallback(() => {
    toggleSettingsView();
  }, [toggleSettingsView]);

  const findCategoryName = useCallback((id: number): string | null => {
    const walk = (nodes: typeof categoryTree): string | null => {
      for (const n of nodes) {
        if (n.id === id) return n.name.includes(' / ') ? n.name.split(' / ').pop()! : n.name;
        const found = walk(n.children);
        if (found) return found;
      }
      return null;
    };
    return walk(categoryTree);
  }, [categoryTree]);

  const enterFavoriteFolder = useCallback((id: number, name: string) => {
    setShowFavorites(false);
    setActiveView('video');
    useVideoStore.getState().clearSelection();
    useVideoStore.getState().enterCategory(id, name);
  }, [setActiveView]);

  const playFavoriteVideo = useCallback((videoId: number) => {
    setShowFavorites(false);
    setActiveView('video');
    useVideoStore.getState().loadCurrentVideo(videoId);
  }, [setActiveView]);

  const favCount = favoriteCategoryIds.length + favoriteVideos.length;

  return (
    <header className="app-top-header rounded-t-2xl border-b border-[var(--border-light)] px-4 py-3 backdrop-blur-sm md:px-6" style={{ background: 'var(--header-bg)' }}>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <h1 className="text-xl font-bold tabular-nums text-[var(--text-primary)]">
            <span className="text-[var(--accent)]">灵</span>
            <span className="text-[color-mix(in_srgb,var(--accent)_62%,#7c3aed)]">境</span>
          </h1>
          <span className="text-sm text-[var(--border-medium)]">|</span>
          <span className="text-sm text-[var(--text-secondary)]">CoreAI</span>
          <span
            className="rounded-md border border-[var(--border-light)] bg-[var(--accent-bg)] px-2 py-0.5 font-mono text-[11px] font-semibold leading-none text-[var(--accent)]"
            title={`P2 ${IS_LITE ? 'Lite' : 'Media'} ${APP_VERSION} · 构建 ${APP_BUILD}`}
          >
            {APP_VERSION_LABEL}
          </span>
        </div>

        <div className="flex items-center gap-3 lg:gap-4">
          <LiveClock active={activeView === 'timecenter'} onClick={() => setActiveView('timecenter')} />

          <div className="flex items-center gap-4 lg:gap-6 text-sm">
            <button
              onClick={() => setActiveView('todo')}
              className="flex items-center gap-2 text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
            >
              <span className="font-medium text-[var(--accent)]">{pendingTodos}</span>
              <span>待办</span>
            </button>
            <button
              onClick={() => setActiveView('pomodoro')}
              className="flex items-center gap-2 text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
            >
              <span className="font-medium text-[var(--success)]">{todaySessions.length}</span>
              <span>今日番茄</span>
            </button>
          </div>

          <div className="relative flex items-center gap-1">
            {!IS_LITE && (
            <button
              ref={favoritesButtonRef}
              onClick={() => setShowFavorites((v) => !v)}
              className={`relative rounded-lg p-2 transition-colors ${showFavorites ? 'bg-[var(--accent-bg)] text-[var(--accent)]' : 'text-[var(--text-secondary)] hover:bg-[var(--bg-accent)] hover:text-[var(--text-primary)]'}`}
              title="观看收藏"
            >
              <Star size={18} />
              {favCount > 0 && (
                <span className="absolute -right-0.5 -top-0.5 flex h-3.5 w-3.5 items-center justify-center rounded-full bg-[var(--accent)] text-[8px] font-medium text-white">
                  {favCount > 9 ? '9+' : favCount}
                </span>
              )}
            </button>
            )}

            {!IS_LITE && showFavorites &&
              createPortal(
                <div
                  ref={favoritesRef}
                  className="fixed z-[9999] mt-2 w-72 max-h-[70vh] overflow-y-auto rounded-xl border border-[var(--border-light)] bg-[var(--bg-card)] p-3 shadow-lg"
                  style={{
                    top: (favoritesButtonRef.current?.getBoundingClientRect().bottom ?? 0) + 8,
                    right: window.innerWidth - (favoritesButtonRef.current?.getBoundingClientRect().right ?? 0),
                  }}
                >
                  <p className="mb-2 text-xs font-semibold text-[var(--text-primary)]">观看收藏</p>

                  {favoriteCategoryIds.length > 0 && (
                    <div className="mb-3">
                      <p className="mb-1.5 text-[11px] font-medium text-[var(--text-secondary)]">收藏的文件夹</p>
                      <div className="space-y-1">
                        {favoriteCategoryIds.map((id) => {
                          const name = findCategoryName(id) ?? `文件夹 ${id}`;
                          return (
                            <div key={`cat-${id}`} className="group flex items-center gap-1">
                              <button
                                onClick={() => enterFavoriteFolder(id, name)}
                                className="flex flex-1 items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-accent)]"
                              >
                                <Folder size={14} className="text-[#c87d2f] shrink-0" />
                                <span className="truncate">{name}</span>
                              </button>
                              <button
                                onClick={() => toggleFavoriteCategory(id)}
                                className="rounded-md p-1 text-[var(--text-muted)] opacity-0 transition-colors hover:text-[var(--danger)] group-hover:opacity-100"
                                title="删除收藏"
                                aria-label="删除收藏"
                              >
                                <X size={12} />
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {favoriteVideos.length > 0 && (
                    <div className="mb-2">
                      <p className="mb-1.5 text-[11px] font-medium text-[var(--text-secondary)]">收藏的视频</p>
                      <div className="space-y-1">
                        {favoriteVideos.map((v) => (
                          <div key={`vid-${v.id}`} className="group flex items-center gap-1">
                            <button
                              onClick={() => playFavoriteVideo(v.id)}
                              className="flex flex-1 items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-accent)]"
                            >
                              <Film size={14} className="text-[var(--accent)] shrink-0" />
                              <span className="truncate">{v.title}</span>
                            </button>
                            <button
                              onClick={() => toggleFavorite(v.id, false)}
                              className="rounded-md p-1 text-[var(--text-muted)] opacity-0 transition-colors hover:text-[var(--danger)] group-hover:opacity-100"
                              title="删除收藏"
                              aria-label="删除收藏"
                            >
                              <X size={12} />
                            </button>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {favLoading && (
                    <p className="py-2 text-center text-xs text-[var(--text-muted)]">加载中...</p>
                  )}

                  {favCount === 0 && !favLoading && (
                    <div className="py-4 text-center">
                      <Star size={20} className="mx-auto mb-1 text-[var(--text-muted)] opacity-40" />
                      <p className="text-xs text-[var(--text-muted)]">暂无收藏</p>
                      <p className="mt-0.5 text-[10px] text-[var(--text-muted)]">在视频站收藏文件夹或视频即可在此查看</p>
                    </div>
                  )}
                </div>,
                document.body
              )}

            <button
              ref={themeButtonRef}
              onClick={() => setShowThemePicker((v) => !v)}
              className={`rounded-lg p-2 transition-colors ${showThemePicker ? 'bg-[var(--accent-bg)] text-[var(--accent)]' : 'text-[var(--text-secondary)] hover:bg-[var(--bg-accent)] hover:text-[var(--text-primary)]'}`}
              title="切换主题"
              aria-label="切换主题"
            >
              <Palette size={18} />
            </button>

            {showThemePicker &&
              createPortal(
                <div
                  ref={themePickerRef}
                  className="theme-picker fixed z-[9999] mt-2 w-[22rem] rounded-2xl border border-[var(--border-light)] bg-[var(--bg-card)] shadow-lg"
                  style={{
                    top: (themeButtonRef.current?.getBoundingClientRect().bottom ?? 0) + 8,
                    right: window.innerWidth - (themeButtonRef.current?.getBoundingClientRect().right ?? 0),
                  }}
                >
                  <div className="theme-picker__head">
                    <div>
                      <p className="theme-picker__title">主题风格</p>
                      <p className="theme-picker__sub">浅色与深色成对出现，点击即可预览</p>
                    </div>
                    <span className="theme-picker__count">{THEME_PRESETS.length} 套</span>
                  </div>

                  <div className="theme-picker__section">
                    <div className="theme-picker__section-head">
                      <span>内置主题</span>
                      <span>{BUILT_IN_THEMES.length}</span>
                    </div>
                    <div className="theme-picker__grid">
                      {BUILT_IN_THEMES.map((theme) => (
                        <ThemeSwatch
                          key={theme.id}
                          theme={theme}
                          active={themeId === theme.id}
                          onSelect={() => useUIStore.getState().setTheme(theme.id)}
                        />
                      ))}
                    </div>
                  </div>

                  <div className="theme-picker__section">
                    <div className="theme-picker__section-head">
                      <span>自定义风格</span>
                      <span>{CUSTOM_THEMES.length}</span>
                    </div>
                    <div className="theme-picker__grid">
                      {CUSTOM_THEMES.map((theme) => (
                        <ThemeSwatch
                          key={theme.id}
                          theme={theme}
                          active={themeId === theme.id}
                          onSelect={() => useUIStore.getState().setTheme(theme.id)}
                        />
                      ))}
                    </div>
                  </div>

                  <div className="theme-picker__foot">
                    <span>当前</span>
                    <strong>{THEME_PRESETS.find((theme) => theme.id === themeId)?.name ?? themeId}</strong>
                    <span className="theme-picker__foot-dot" />
                    <span>点击空白处关闭</span>
                  </div>
                </div>,
                document.body
              )}
            <button
              onClick={toggleChat}
              className={`p-2 rounded-lg transition-colors relative ${
                chatOpen
                  ? 'bg-[var(--accent-bg)] text-[var(--accent)]'
                  : 'text-[var(--text-secondary)] hover:bg-[var(--bg-accent)] hover:text-[var(--text-primary)]'
              }`}
              title={chatOpen ? '关闭灵境小助手' : '打开灵境小助手'}
              aria-label={chatOpen ? '关闭灵境小助手' : '打开灵境小助手'}
            >
              <Bot size={18} />
            </button>
            <button
              onClick={() => setShowNotifications(!showNotifications)}
              className="relative rounded-lg p-2 text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-accent)] hover:text-[var(--text-primary)]"
              title="通知"
              aria-label="通知"
            >
              <Bell size={18} />
              {unreadCount > 0 && (
                <span className="absolute -right-0.5 -top-0.5 flex h-4 w-4 items-center justify-center rounded-full bg-[var(--danger)] text-xs font-medium text-white">
                  {unreadCount > 9 ? '9+' : unreadCount}
                </span>
              )}
            </button>
            <button
              onClick={handleToggleSettings}
              className={`p-2 rounded-lg transition-colors ${
                activeView === 'settings'
                  ? 'bg-[var(--accent-bg)] text-[var(--accent)]'
                  : 'text-[var(--text-secondary)] hover:bg-[var(--bg-accent)] hover:text-[var(--text-primary)]'
              }`}
              title={activeView === 'settings' ? '返回上一页' : '打开设置'}
              aria-label={activeView === 'settings' ? '返回上一页' : '打开设置'}
            >
              <Settings size={18} />
            </button>
          </div>

          {currentUser && (
            <div className="flex items-center gap-2 border-l border-[var(--border-light)] pl-2">
              <span className="text-xs font-medium text-[var(--text-secondary)]">{currentUser}</span>
              <button
                onClick={logout}
                className="rounded-lg p-1.5 text-[var(--text-muted)] transition-colors hover:text-[var(--danger)]"
                title="退出登录"
                aria-label="退出登录"
              >
                <LogOut size={14} />
              </button>
            </div>
          )}
        </div>
      </div>
      <NotificationPanel isOpen={showNotifications} onClose={() => setShowNotifications(false)} />
    </header>
  );
};
