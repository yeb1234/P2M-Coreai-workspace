import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { SESSION_USER_KEY } from '../lib/authApi';
import { apiFetch, clearApiCache } from '../lib/videoApi';

const jsonResponse = (body: unknown) =>
  new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });

describe('apiFetch GET cache', () => {
  beforeEach(() => {
    localStorage.setItem(SESSION_USER_KEY, '69');
    clearApiCache();
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ ok: true })));
  });

  afterEach(() => {
    clearApiCache();
    vi.unstubAllGlobals();
    localStorage.clear();
  });

  it('merges concurrent GETs and reuses the short TTL cache', async () => {
    const [a, b] = await Promise.all([apiFetch('/api/test-cache'), apiFetch('/api/test-cache')]);
    expect(a).toEqual({ ok: true });
    expect(b).toEqual({ ok: true });
    expect(vi.mocked(fetch)).toHaveBeenCalledTimes(1);

    await apiFetch('/api/test-cache');
    expect(vi.mocked(fetch)).toHaveBeenCalledTimes(1);
  });

  it('clears GET cache after a successful write', async () => {
    await apiFetch('/api/test-cache');
    await apiFetch('/api/test-cache', { method: 'POST', body: '{}' });
    await apiFetch('/api/test-cache');
    expect(vi.mocked(fetch)).toHaveBeenCalledTimes(3);
  });

  it('keeps different users in different cache entries', async () => {
    await apiFetch('/api/test-cache');
    localStorage.setItem(SESSION_USER_KEY, '70');
    await apiFetch('/api/test-cache');
    expect(vi.mocked(fetch)).toHaveBeenCalledTimes(2);
  });

  it('does not let an in-flight GET repopulate stale data after a write', async () => {
    let resolveGet: ((value: Response) => void) | undefined;
    const fetchMock = vi
      .fn()
      .mockImplementationOnce(
        () => new Promise<Response>((resolve) => {
          resolveGet = resolve;
        }),
      )
      .mockResolvedValueOnce(jsonResponse({ ok: 'write' }))
      .mockResolvedValueOnce(jsonResponse({ ok: 'fresh' }));
    vi.stubGlobal('fetch', fetchMock);

    const staleGet = apiFetch('/api/test-race');
    await apiFetch('/api/test-race', { method: 'POST', body: '{}' });
    resolveGet?.(jsonResponse({ ok: 'stale' }));
    expect(await staleGet).toEqual({ ok: 'stale' });

    expect(await apiFetch('/api/test-race')).toEqual({ ok: 'fresh' });
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('allows a caller to disable caching for one request', async () => {
    await apiFetch('/api/test-cache', { cacheTtlMs: 0 });
    await apiFetch('/api/test-cache', { cacheTtlMs: 0 });
    expect(vi.mocked(fetch)).toHaveBeenCalledTimes(2);
  });
});
