import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { AppErrorBoundary } from '../components/shared/AppErrorBoundary';
import { claimPreloadAutoReload } from '../lib/preloadRecovery';

function ThrowingChild(): never {
  throw new Error('chunk load failed');
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('AppErrorBoundary', () => {
  it('renders children normally when there is no error', () => {
    render(
      <AppErrorBoundary>
        <div>工作台内容</div>
      </AppErrorBoundary>,
    );
    expect(screen.getByText('工作台内容')).toBeTruthy();
  });

  it('shows a reloadable fallback instead of a white screen when rendering throws', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    render(
      <AppErrorBoundary>
        <ThrowingChild />
      </AppErrorBoundary>,
    );
    expect(screen.getByRole('alert')).toBeTruthy();
    expect(screen.getByText('页面加载失败')).toBeTruthy();
    expect(screen.getByRole('button', { name: '重新加载' })).toBeTruthy();
  });
});

describe('claimPreloadAutoReload', () => {
  function memoryStorage() {
    const data = new Map<string, string>();
    return {
      getItem: (key: string) => data.get(key) ?? null,
      setItem: (key: string, value: string) => {
        data.set(key, value);
      },
    };
  }

  it('allows one automatic reload and blocks repeats within the cooldown', () => {
    const storage = memoryStorage();
    expect(claimPreloadAutoReload(100_000, storage)).toBe(true);
    expect(claimPreloadAutoReload(105_000, storage)).toBe(false);
    expect(claimPreloadAutoReload(116_000, storage)).toBe(true);
  });

  it('falls back to the error boundary when storage is unavailable', () => {
    expect(claimPreloadAutoReload(100_000, null)).toBe(false);
  });
});