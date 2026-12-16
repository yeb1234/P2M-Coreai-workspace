import { Component, type ErrorInfo, type ReactNode } from 'react';

interface AppErrorBoundaryProps {
  children: ReactNode;
}

interface AppErrorBoundaryState {
  hasError: boolean;
}

/**
 * 兜住路由懒加载 chunk 失败或首屏渲染异常，避免 Electron / 浏览器只剩白屏。
 * 真正的重连与离线页由页面刷新后接管；这里只在自动刷新冷却后给出手动入口。
 */
export class AppErrorBoundary extends Component<AppErrorBoundaryProps, AppErrorBoundaryState> {
  state: AppErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): AppErrorBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('[P2] 页面渲染失败', error, info.componentStack);
  }

  private handleReload = () => {
    window.location.reload();
  };

  render() {
    if (!this.state.hasError) return this.props.children;

    return (
      <div
        role="alert"
        style={{
          minHeight: '100vh',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: '24px',
          boxSizing: 'border-box',
          background: 'var(--bg-body, #f4f1ea)',
          color: 'var(--text-primary, #292524)',
        }}
      >
        <div
          style={{
            width: '100%',
            maxWidth: '460px',
            padding: '28px',
            borderRadius: '16px',
            border: '1px solid var(--border, #e7e1d8)',
            background: 'var(--bg-card, #fffdf9)',
            boxShadow: '0 12px 32px rgba(41, 37, 36, 0.08)',
          }}
        >
          <h1 style={{ margin: 0, fontSize: '20px', fontWeight: 600 }}>页面加载失败</h1>
          <p style={{ margin: '10px 0 0', fontSize: '14px', lineHeight: 1.7, color: 'var(--text-secondary, #57534e)' }}>
            可能是网络断开或资源临时加载失败。桌面端会自动回到离线重连页，网络恢复后自动继续。
          </p>
          <button
            type="button"
            onClick={this.handleReload}
            style={{
              marginTop: '18px',
              padding: '9px 16px',
              borderRadius: '10px',
              border: '1px solid var(--border, #d6cfc4)',
              background: 'var(--accent, #292524)',
              color: '#fff',
              fontSize: '14px',
              cursor: 'pointer',
            }}
          >
            重新加载
          </button>
        </div>
      </div>
    );
  }
}