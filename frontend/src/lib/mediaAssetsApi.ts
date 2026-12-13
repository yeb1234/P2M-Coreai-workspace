import { apiFetch } from './videoApi';

/**
 * 媒体素材治理（缩略图 / 雪碧图）后台接口。
 *
 * 接口路径与响应结构已与后端并行实现冻结，前端严格按此编码，不自造字段。
 * 后台未启用该功能时：GET 返回 404 / 403 或网络失败，调用方需静默降级。
 */

export type MediaAssetKind = 'thumbnails' | 'sprites';
export type MediaAssetActionKind = MediaAssetKind | 'all';

export interface MediaAssetKindStatus {
  queued: number;
  inflight: number;
  succeeded: number;
  failed: number;
  /** 待生成数量（素材存在但尚未产出缩略图/雪碧图） */
  missing: number;
  /** 已放弃数量（多次失败后永久跳过） */
  failed_permanent: number;
  paused: boolean;
  last_scan_at: number | null;
  last_error: string | null;
}

export interface MediaAssetsStatus {
  thumbnails: MediaAssetKindStatus;
  sprites: MediaAssetKindStatus;
}

export interface MediaAssetActionResult {
  ok: boolean;
  status: MediaAssetsStatus;
}

export interface MediaAssetRetryResult {
  ok: boolean;
  queued: number;
  status: MediaAssetsStatus;
}

const EMPTY_KIND_STATUS: MediaAssetKindStatus = {
  queued: 0,
  inflight: 0,
  succeeded: 0,
  failed: 0,
  missing: 0,
  failed_permanent: 0,
  paused: false,
  last_scan_at: null,
  last_error: null,
};

function asNonNegativeInt(value: unknown): number {
  const n = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
}

function asTimestamp(value: unknown): number | null {
  const n = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(n) && n > 0 ? n : null;
}

function asStringOrNull(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  const text = String(value).trim();
  return text || null;
}

/** 防御性归一化：后端字段缺失或类型漂移时不要让面板崩。 */
function normalizeKindStatus(raw: Partial<MediaAssetKindStatus> | undefined): MediaAssetKindStatus {
  if (!raw || typeof raw !== 'object') return { ...EMPTY_KIND_STATUS };
  return {
    queued: asNonNegativeInt(raw.queued),
    inflight: asNonNegativeInt(raw.inflight),
    succeeded: asNonNegativeInt(raw.succeeded),
    failed: asNonNegativeInt(raw.failed),
    missing: asNonNegativeInt(raw.missing),
    failed_permanent: asNonNegativeInt(raw.failed_permanent),
    paused: raw.paused === true,
    last_scan_at: asTimestamp(raw.last_scan_at),
    last_error: asStringOrNull(raw.last_error),
  };
}

function normalizeStatus(raw: unknown): MediaAssetsStatus {
  const record = (raw ?? {}) as Partial<Record<MediaAssetKind, Partial<MediaAssetKindStatus>>>;
  return {
    thumbnails: normalizeKindStatus(record.thumbnails),
    sprites: normalizeKindStatus(record.sprites),
  };
}

export function fetchMediaAssetsStatus(): Promise<MediaAssetsStatus> {
  // 面板自身按 15s 节流轮询，这里关掉 GET 缓存，避免读到过期的排队/失败计数。
  return apiFetch<unknown>('/api/admin/media-assets/status', { cacheTtlMs: 0 }).then(normalizeStatus);
}

export function pauseMediaAssets(kind: MediaAssetActionKind): Promise<MediaAssetActionResult> {
  return apiFetch<MediaAssetActionResult>('/api/admin/media-assets/pause', {
    method: 'POST',
    body: JSON.stringify({ kind }),
  });
}

export function resumeMediaAssets(kind: MediaAssetActionKind): Promise<MediaAssetActionResult> {
  return apiFetch<MediaAssetActionResult>('/api/admin/media-assets/resume', {
    method: 'POST',
    body: JSON.stringify({ kind }),
  });
}

export function retryMediaAssets(kind: MediaAssetActionKind, limit?: number): Promise<MediaAssetRetryResult> {
  const body: { kind: MediaAssetActionKind; limit?: number } = { kind };
  if (typeof limit === 'number' && Number.isFinite(limit) && limit > 0) {
    body.limit = Math.floor(limit);
  }
  return apiFetch<MediaAssetRetryResult>('/api/admin/media-assets/retry', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}
