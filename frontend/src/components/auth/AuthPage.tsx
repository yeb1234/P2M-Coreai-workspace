import React, { useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  BookOpenCheck,
  Bot,
  CalendarDays,
  ChartBar,
  Eye,
  EyeOff,
  Loader2,
  LockKeyhole,
  NotebookPen,
  PlaySquare,
  Settings2,
  ShieldCheck,
  Sparkles,
  UserRound,
} from './AuthIcons';
import { useAuthStore } from '../../stores/authStore';
import { IS_LITE } from '../../config/appProfile';
import { APP_BUILD, APP_VERSION } from '../../config/appMeta';
import { DEMO_CREDENTIALS, IS_DEMO } from '../../lib/demoMode';

// 只记住用户名。早期版本把明文密码也塞进 localStorage 实现「记住密码」——
// 那是把口令写在硬盘上，任何 XSS 或共享电脑都能直接读走。
// 密码交给浏览器自带的凭据管理器（下面的 autoComplete 属性），
// 它加密存储且与系统钥匙串绑定，比自建方案安全得多。
const REMEMBER_KEY = 'p2m-remember-username';

function loadRememberedUsername(): string {
  try {
    // 旧版本把 { username, password } 明文存在 p2m-remember 里；
    // 发现即清除，绝不让它继续留在共享浏览器中。
    localStorage.removeItem('p2m-remember');
    localStorage.removeItem('p2m-password');
    localStorage.removeItem('p2m-auth-token');

    const legacyLastUsername = localStorage.getItem('p2m-last-username');
    if (legacyLastUsername && !localStorage.getItem(REMEMBER_KEY)) {
      localStorage.setItem(REMEMBER_KEY, legacyLastUsername);
      localStorage.removeItem('p2m-last-username');
    }
    return localStorage.getItem(REMEMBER_KEY) || '';
  } catch {
    return '';
  }
}

/**
 * 品牌标记：三层叠放的「工作台 / 资料 / 资产」结构，不依赖汉字。
 * 用内联 SVG，首屏不额外发请求，也能直接吃主题的 --accent。
 */
const BrandMark: React.FC = () => (
  <svg viewBox="0 0 32 32" role="presentation" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round">
    <path d="M16 4.5 27 10.5 16 16.5 5 10.5 16 4.5Z" fill="currentColor" fillOpacity="0.1" />
    <path d="m5 15.5 11 6 11-6" />
    <path d="m5 20.5 11 6 11-6" />
    <circle cx="16" cy="10.5" r="1.15" fill="currentColor" stroke="none" />
  </svg>
);

const SYSTEM_MODULES = [
  { icon: CalendarDays, title: '任务与日程', desc: '待办、日历、提醒' },
  { icon: NotebookPen, title: '笔记与资料', desc: '便签、Markdown、书签' },
  { icon: PlaySquare, title: '学习与视频', desc: '学习路径、视频库、字幕' },
  { icon: ChartBar, title: '统计与复盘', desc: '专注、习惯、Token 用量' },
  { icon: Bot, title: 'AI 助手', desc: '检索、问答、工具调用' },
  { icon: Settings2, title: '系统管理', desc: '用户、插件、配置资产' },
] as const;

// Lite 页面里视频、学习路径、书签、习惯、Token 等入口在构建期就被裁掉了，
// 登录页不能继续写完整版的功能清单，否则用户进来会找不到。
const LITE_MODULES = [
  { icon: CalendarDays, title: '任务与日程', desc: '待办、日历、提醒' },
  { icon: NotebookPen, title: '笔记与资料', desc: '便签、Markdown' },
  { icon: BookOpenCheck, title: '面试与题库', desc: '模拟面试、题目、知识库' },
  { icon: ChartBar, title: '专注与统计', desc: '番茄钟、时间中心、统计' },
  { icon: Bot, title: 'AI 助手', desc: '检索、问答、工具调用' },
  { icon: Settings2, title: '系统管理', desc: '用户、插件、配置资产' },
] as const;

export const AuthPage: React.FC = () => {
  // 登录页只读一次本机记忆的用户名；不要每次输入都扫 localStorage。
  const [rememberedName] = useState(loadRememberedUsername);
  const [isRegister, setIsRegister] = useState(false);
  const [username, setUsername] = useState(DEMO_CREDENTIALS?.username || rememberedName);
  const [password, setPassword] = useState(DEMO_CREDENTIALS?.password || '');
  const [remember, setRemember] = useState(!!(DEMO_CREDENTIALS?.username || rememberedName));
  const [confirm, setConfirm] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);

  const { login, register, error, clearError } = useAuthStore();
  const modules = IS_LITE ? LITE_MODULES : SYSTEM_MODULES;
  const brandName = IS_LITE ? 'P2 Lite 办公系统' : '灵境办公系统';
  const brandMeta = IS_LITE ? 'P2 LITE' : 'P2 WORKSPACE';
  const brandLead = IS_LITE
    ? '保留待办、日历、笔记、面试题库、专注统计和 AI 助手。数据按用户隔离保存。'
    : '一个账号进入待办、日历、笔记、学习路径、视频资料和 AI 助手。数据按用户隔离保存，默认留在本机。';

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    clearError();
    if (isRegister && password !== confirm) {
      useAuthStore.setState({ error: '两次密码不一致' });
      return;
    }
    setLoading(true);
    const fn = isRegister ? register : login;
    const ok = await fn(username, password);
    // 只存用户名，绝不存密码
    if (ok && remember) {
      localStorage.setItem(REMEMBER_KEY, username);
    } else if (ok && !remember) {
      localStorage.removeItem(REMEMBER_KEY);
    }
    setLoading(false);
  };

  const toggleMode = () => {
    setIsRegister((v) => {
      const next = !v;
      clearError();
      setConfirm('');
      setShowPassword(false);
      if (next) {
        setPassword('');
      } else if (DEMO_CREDENTIALS) {
        setUsername(DEMO_CREDENTIALS.username);
        setPassword(DEMO_CREDENTIALS.password);
      }
      return next;
    });
  };

  return (
    <div className="auth-shell min-h-screen" data-edition={IS_LITE ? 'lite' : 'full'}>
      <main className="auth-stage">
        <section className="auth-brand" aria-label={IS_LITE ? 'P2 Lite 办公系统介绍' : '灵境办公系统介绍'}>
          <div className="auth-brand__top">
            <span className="auth-brand__mark" aria-hidden="true"><BrandMark /></span>
            <div className="auth-brand__identity">
              <span className="auth-brand__name">
                {brandName}
                {IS_LITE && <span className="auth-brand__edition">LITE</span>}
              </span>
              <span className="auth-brand__meta">
                <span>{brandMeta}</span>
                <span className="auth-brand__version" title={`当前版本 ${APP_VERSION} · 构建 ${APP_BUILD}`}>
                  v{APP_VERSION}
                </span>
                <span className="auth-brand__build">BUILD {APP_BUILD}</span>
              </span>
            </div>
            <span className="auth-brand__status">
              <span className="auth-brand__status-dot" />
              服务正常
            </span>
          </div>

          <div className="auth-brand__copy">
            <p className="auth-eyebrow">
              <span className="auth-eyebrow__line" />
              {IS_LITE ? 'P2 LITE 系统入口' : 'P2 系统入口'}
            </p>
            <h1 className="auth-brand__title">
              个人工作与学习
              <br />
              统一管理平台
            </h1>
            <p className="auth-brand__lead">{brandLead}</p>
          </div>

          <div className="auth-modules" aria-label="系统功能">
            <div className="auth-modules__head">
              <span>核心功能</span>
              <span>06 MODULES</span>
            </div>
            <div className="auth-module-grid">
              {modules.map(({ icon: Icon, title, desc }) => (
                <div className="auth-module" key={title}>
                  <span className="auth-module__icon"><Icon size={16} /></span>
                  <div className="min-w-0">
                    <p className="auth-module__title">{title}</p>
                    <p className="auth-module__desc">{desc}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="auth-brand__footer">
            {IS_LITE ? (
              <>
                <span><strong>LITE {APP_VERSION}</strong> 轻量版</span>
                <span><strong>15</strong> 功能页面</span>
                <span><strong>USER</strong> 账号数据隔离</span>
              </>
            ) : (
              <>
                <span><strong>P2 {APP_VERSION}</strong> 系统版本</span>
                <span><strong>LOCAL</strong> 本地优先存储</span>
                <span><strong>USER</strong> 账号数据隔离</span>
              </>
            )}
          </div>
        </section>

        <section className="auth-panel-wrap" aria-label="登录">
          <div className="auth-panel">
            <div className="auth-panel__topline" aria-hidden="true" />
            <div className="auth-panel__badge" aria-hidden="true">P2</div>

            <div className="auth-panel__header">
              <p className="auth-panel__eyebrow">{isRegister ? 'CREATE ACCOUNT' : 'ACCOUNT SIGN-IN'}</p>
              <h2>{isRegister ? '创建账号' : '登录工作台'}</h2>
              <p>
                {isRegister
                  ? '账号创建后，数据按用户隔离保存。'
                  : IS_LITE
                    ? '请使用 P2 Lite 账号和密码登录系统。'
                    : '请使用你的账号和密码登录系统。'}
              </p>
            </div>

            {IS_DEMO && !isRegister && (
              <div className="auth-demo-note">
                <Sparkles size={15} className="auth-demo-note__icon" />
                <div className="min-w-0">
                  <p className="auth-demo-note__title">演示账号已填充</p>
                  <p className="auth-demo-note__body">
                    {DEMO_CREDENTIALS
                      ? <>账号 <code>{DEMO_CREDENTIALS.username}</code> · 密码 <code>{DEMO_CREDENTIALS.password}</code></>
                      : '直接点「登录系统」即可体验。'}
                  </p>
                  <p className="auth-demo-note__hint">演示数据仅用于功能展示，不影响正式账号。</p>
                </div>
              </div>
            )}

            <form onSubmit={handleSubmit} className="auth-form">
              <div className="auth-field">
                <label htmlFor="auth-username">账号</label>
                <div className="auth-input-shell">
                  <UserRound size={16} className="auth-input-shell__icon" aria-hidden="true" />
                  <input
                    id="auth-username"
                    type="text"
                    value={username}
                    aria-invalid={Boolean(error)}
                    aria-describedby={error ? 'auth-error' : undefined}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder="输入用户名"
                    autoFocus
                    autoComplete="username"
                  />
                </div>
              </div>

              <div className="auth-field">
                <label htmlFor="auth-password">密码</label>
                <div className="auth-input-shell">
                  <LockKeyhole size={16} className="auth-input-shell__icon" aria-hidden="true" />
                  <input
                    id="auth-password"
                    type={showPassword ? 'text' : 'password'}
                    value={password}
                    aria-invalid={Boolean(error)}
                    aria-describedby={error ? 'auth-error' : undefined}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder={isRegister ? '至少 8 位，含字母和数字' : '输入密码'}
                    autoComplete={isRegister ? 'new-password' : 'current-password'}
                  />
                  <button
                    type="button"
                    className="auth-input-shell__action"
                    onClick={() => setShowPassword((value) => !value)}
                    aria-label={showPassword ? '隐藏密码' : '显示密码'}
                    title={showPassword ? '隐藏密码' : '显示密码'}
                  >
                    {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
                  </button>
                </div>
              </div>

              {isRegister && (
                <div className="auth-field">
                  <label htmlFor="auth-confirm">确认密码</label>
                  <div className="auth-input-shell">
                    <ShieldCheck size={16} className="auth-input-shell__icon" aria-hidden="true" />
                    <input
                      id="auth-confirm"
                      type={showPassword ? 'text' : 'password'}
                      value={confirm}
                      aria-invalid={Boolean(error)}
                      aria-describedby={error ? 'auth-error' : undefined}
                      onChange={(e) => setConfirm(e.target.value)}
                      placeholder="再次输入密码"
                      autoComplete="new-password"
                    />
                  </div>
                </div>
              )}

              {!isRegister && (
                <div className="auth-form__meta">
                  <label className="auth-check">
                    <input
                      type="checkbox"
                      checked={remember}
                      onChange={(e) => setRemember(e.target.checked)}
                    />
                    <span>记住账号</span>
                  </label>
                  <span className="auth-form__secure">
                    <ShieldCheck size={12} />
                    密码不落盘
                  </span>
                </div>
              )}

              {error && (
                <p id="auth-error" role="alert" className="auth-error">
                  <AlertCircle size={14} />
                  <span>{error}</span>
                </p>
              )}

              <button type="submit" disabled={loading} className="auth-submit">
                {loading ? (
                  <Loader2 size={16} className="animate-spin" />
                ) : (
                  <ArrowRight size={16} />
                )}
                <span>{isRegister ? '创建账号' : '登录系统'}</span>
                <span className="auth-submit__sheen" aria-hidden="true" />
              </button>
            </form>

            <div className="auth-panel__switch">
              {IS_DEMO ? (
                <span>演示环境不开放注册</span>
              ) : (
                <button type="button" onClick={toggleMode}>
                  {isRegister ? '已有账号？返回登录' : '没有账号？创建一个账号'}
                  <ArrowRight size={12} />
                </button>
              )}
            </div>

            <footer className="auth-panel__footer">
              <ShieldCheck size={12} />
              <span>会话仅保存在本机 · 账号数据按用户隔离</span>
            </footer>
          </div>

          <p className="auth-build">
            <span>{IS_LITE ? `P2 LITE v${APP_VERSION}` : `P2 WORKSPACE v${APP_VERSION}`}</span>
            <span className="auth-build__dot" />
            <span>BUILD {APP_BUILD}</span>
            <span className="auth-build__dot" />
            <span>{IS_LITE ? 'LITE / 15 PAGES' : 'LOCAL FIRST / CN'}</span>
          </p>
        </section>
      </main>
    </div>
  );
};
