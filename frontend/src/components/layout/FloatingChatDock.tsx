import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useLocation } from 'react-router-dom';
import {
  ArrowUpRight,
  Bot,
  ChevronUp,
  FlaskConical,
  Layers3,
  MessageCircle,
  Mic,
  Sparkles,
  X,
} from 'lucide-react';
import { useAIStore, useUIStore } from '../../stores';
import { IS_LITE } from '../../config/appProfile';

type ProductId = 'media' | 'lite' | 'transcribe' | 'demo';

interface ProductEntry {
  id: ProductId;
  name: string;
  subtitle: string;
  meta: string;
  accent: string;
  icon: React.ReactNode;
  current?: boolean;
  view?: 'video' | 'media' | 'transcribe' | 'dashboard';
  externalUrl?: string;
}

function trimUrl(value: string | undefined) {
  return (value || '').trim().replace(/\/+$/, '');
}

/**
 * 同一台机器上的兄弟站点。
 *
 * 线上若挂在不同域名下，用 VITE_P2_*_URL 覆盖；本地默认按当前 hostname
 * 拼端口，这样 localhost / 127.0.0.1 / 局域网 IP 三种访问方式都不会串。
 */
function siblingUrl(port: number) {
  if (typeof window === 'undefined') return '';
  return `${window.location.protocol}//${window.location.hostname}:${port}`;
}

function getProductUrl(value: string | undefined, port: number) {
  return trimUrl(value) || siblingUrl(port);
}

const LITE_URL = getProductUrl(import.meta.env.VITE_P2_LITE_URL, 12315);
const DEMO_URL = getProductUrl(import.meta.env.VITE_P2_DEMO_URL, 12316);
const MEDIA_URL = getProductUrl(import.meta.env.VITE_P2_MEDIA_URL, 12302);
const TRANSCRIBE_URL = getProductUrl(import.meta.env.VITE_P2_TRANSCRIBE_URL, 12703);
const IS_DEMO = String(import.meta.env.VITE_DEMO_MODE || '').trim().toLowerCase() === 'true';

const QUICK_PROMPTS = IS_LITE
  ? ['看看我最近 7 天的学习状态', '讲讲这道面试题的考点', '把刚才的结论整理成笔记']
  : ['帮我安排今天', '查一条视频片段', '把结论整理成笔记'];

export const FloatingChatDock: React.FC = () => {
  const location = useLocation();
  const chatOpen = useAIStore((s) => s.chatOpen);
  const setChatOpen = useAIStore((s) => s.setChatOpen);
  const setPendingPrompt = useAIStore((s) => s.setPendingPrompt);
  const setActiveView = useUIStore((s) => s.setActiveView);

  const rootRef = useRef<HTMLDivElement>(null);
  const [hovered, setHovered] = useState(false);
  const [pinned, setPinned] = useState(false);
  const menuOpen = hovered || pinned;

  const closeMenu = () => {
    setHovered(false);
    setPinned(false);
  };

  const openChat = (prompt?: string) => {
    if (prompt) setPendingPrompt(prompt);
    closeMenu();
    setChatOpen(true);
  };

  const products = useMemo<ProductEntry[]>(() => {
    const entries: ProductEntry[] = [
      {
        id: 'media',
        name: 'P2 Media',
        subtitle: '完整版 · 视频知识库',
        meta: '29+3 页',
        accent: '#e0528f',
        icon: <Sparkles size={16} />,
        current: !IS_LITE,
        view: IS_LITE ? undefined : 'video',
        externalUrl: IS_LITE ? MEDIA_URL : undefined,
      },
      {
        id: 'lite',
        name: 'P2 Lite',
        subtitle: IS_LITE ? '轻量工作台 · 15 页' : '轻量版 · 2GB 口径',
        meta: IS_LITE ? '15 页' : '12315',
        accent: '#0f766e',
        icon: <Layers3 size={16} />,
        current: IS_LITE && !IS_DEMO,
        view: IS_LITE && !IS_DEMO ? 'dashboard' : undefined,
        externalUrl: IS_LITE && !IS_DEMO ? undefined : LITE_URL,
      },
      {
        id: 'transcribe',
        name: 'P2 Transcribe',
        subtitle: '独立转写控制台',
        meta: IS_LITE ? '介绍页' : '12703',
        accent: '#356fd1',
        icon: <Mic size={16} />,
        view: IS_LITE ? 'transcribe' : undefined,
        externalUrl: IS_LITE ? undefined : TRANSCRIBE_URL,
      },
      {
        id: 'demo',
        name: 'P2 Lite Demo',
        subtitle: IS_DEMO ? '当前演示环境' : '预置数据 · 演示环境',
        meta: IS_DEMO ? '预置数据' : 'demo',
        accent: '#b06a18',
        icon: <FlaskConical size={16} />,
        current: IS_DEMO,
        view: IS_DEMO ? 'dashboard' : undefined,
        externalUrl: IS_DEMO ? undefined : DEMO_URL,
      },
    ];
    return entries;
  }, []);

  useEffect(() => {
    if (!menuOpen) return undefined;
    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) closeMenu();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closeMenu();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [menuOpen]);

  // 换页后不要把一个产品面板挂在半空。
  useEffect(() => {
    closeMenu();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname]);

  if (chatOpen) return null;

  const dock = (
    <div
      ref={rootRef}
      className="p2-float-dock"
      data-testid="p2-floating-chat"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      {menuOpen && (
        <section
          id="p2-product-dock"
          role="dialog"
          aria-label="灵境小助手与 P2 产品入口"
          className="p2-chat-dock"
          data-testid="p2-product-dock"
          onMouseEnter={() => setHovered(true)}
          onMouseLeave={() => setHovered(false)}
        >
          <div className="p2-chat-dock__hero">
            <div className="p2-chat-dock__hero-art" aria-hidden="true">
              <span className="p2-chat-dock__hero-bot">
                <Bot size={34} strokeWidth={1.8} />
              </span>
            </div>
            <div className="p2-chat-dock__hero-shade" />
            <div className="p2-chat-dock__hero-content">
              <p className="p2-chat-dock__eyebrow">
                <Bot size={11} />
                AI ASSISTANT · P2 {IS_LITE ? (IS_DEMO ? 'LITE DEMO' : 'LITE') : 'MEDIA'}
              </p>
              <h2 className="p2-chat-dock__title">灵境小助手</h2>
              <p className="p2-chat-dock__subtitle">
                对话、检索与 P2 产品入口，都在这里
              </p>
              <span className="p2-chat-dock__online">
                <span className="p2-chat-dock__online-dot" />
                在线
              </span>
            </div>
            <button
              type="button"
              onClick={closeMenu}
              className="p2-chat-dock__close no-touch-min"
              aria-label="收起产品入口"
            >
              <X size={13} />
            </button>
          </div>

          <div className="p2-chat-dock__body">
            <div className="p2-chat-dock__quick-head">
              <span>先从一句话开始</span>
              <span className="p2-chat-dock__version">
                {IS_DEMO ? '15 页 · 演示版' : IS_LITE ? '15 页 · 轻量版' : '29+3 页 · 完整版'}
              </span>
            </div>
            <div className="p2-chat-dock__quick-list">
              {QUICK_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => openChat(prompt)}
                  className="p2-quick-chip no-touch-min"
                >
                  <MessageCircle size={11} />
                  <span>{prompt}</span>
                  <ArrowUpRight size={10} className="p2-quick-chip__arrow" />
                </button>
              ))}
            </div>

            <div className="p2-chat-dock__section-head">
              <span>P2 产品矩阵</span>
              <span className="p2-chat-dock__section-note">4 个形态</span>
            </div>
            <div className="p2-product-grid">
              {products.map((product) => {
                const content = (
                  <>
                    <span
                      className="p2-product-card__icon"
                      style={{
                        color: product.accent,
                        background: `color-mix(in srgb, ${product.accent} 12%, var(--bg-elevated))`,
                      }}
                    >
                      {product.icon}
                    </span>
                    <span className="p2-product-card__copy">
                      <span className="p2-product-card__title-row">
                        <span className="p2-product-card__name">{product.name}</span>
                        {product.current && (
                          <span className="p2-product-card__current">当前</span>
                        )}
                      </span>
                      <span className="p2-product-card__subtitle">{product.subtitle}</span>
                      <span className="p2-product-card__meta">{product.meta}</span>
                    </span>
                    <ArrowUpRight size={13} className="p2-product-card__arrow" />
                  </>
                );

                if (product.externalUrl) {
                  return (
                    <a
                      key={product.id}
                      href={product.externalUrl}
                      target="_blank"
                      rel="noreferrer noopener"
                      onClick={closeMenu}
                      className="p2-product-card"
                      data-testid={`p2-product-${product.id}`}
                      aria-label={`打开 ${product.name}`}
                    >
                      {content}
                    </a>
                  );
                }

                return (
                  <button
                    key={product.id}
                    type="button"
                    onClick={() => {
                      closeMenu();
                      if (product.view) setActiveView(product.view);
                    }}
                    className="p2-product-card"
                    data-testid={`p2-product-${product.id}`}
                    aria-label={`打开 ${product.name}`}
                  >
                    {content}
                  </button>
                );
              })}
            </div>

            <button
              type="button"
              onClick={() => openChat()}
              className="p2-chat-dock__open-chat"
            >
              <span className="p2-chat-dock__open-chat-icon">
                <MessageCircle size={15} />
              </span>
              <span>
                <strong>打开完整对话</strong>
                <small>带上当前页面上下文</small>
              </span>
              <ArrowUpRight size={15} />
            </button>
          </div>
        </section>
      )}

      <div className="p2-orb-cluster">
        <button
          type="button"
          onClick={() => {
            setPinned((value) => !value);
            setHovered(false);
          }}
          className={`p2-orb-satellite no-touch-min ${menuOpen ? 'is-active' : ''}`}
          aria-label={menuOpen ? '收起 P2 产品入口' : '展开 P2 产品入口'}
          aria-expanded={menuOpen}
          aria-controls="p2-product-dock"
          title="P2 产品矩阵"
        >
          <Layers3 size={13} />
          <span className="p2-orb-satellite__dot" />
        </button>

        <span className="p2-orb-label" aria-hidden="true">
          <span className="p2-orb-label__kicker">AI 助手</span>
          <span className="p2-orb-label__main">点我聊聊</span>
          <ChevronUp size={11} />
        </span>

        <button
          type="button"
          onClick={() => openChat()}
          className="p2-orb"
          data-testid="p2-floating-chat-orb"
          aria-label="打开灵境小助手"
          title="打开灵境小助手"
        >
          <span className="p2-orb__bubble">
            <Bot size={28} strokeWidth={1.9} aria-hidden="true" />
          </span>
          <span className="p2-orb__status" title="在线" />
        </button>
      </div>
    </div>
  );

  return createPortal(dock, document.body);
};
