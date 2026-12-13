import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, ImageIcon, Images, Pause, Play, RefreshCw, RotateCcw } from 'lucide-react';
import { ApiError } from '../../lib/videoApi';
import {
  fetchMediaAssetsStatus,
  pauseMediaAssets,
  resumeMediaAssets,
  retryMediaAssets,
  type MediaAssetActionKind,
  type MediaAssetKind,
  type MediaAssetKindStatus,
  type MediaAssetsStatus,
} from '../../lib/mediaAssetsApi';
import { SettingsHint, SettingsSectionTitle } from './SettingsPrimitives';

const POLL_INTERVAL_MS = 15_000;

const KIND_META: Record<MediaAssetKind, { label: string; icon: React.ReactNode; hint: string }> = {
  thumbnails: { label: '缩略图', icon: <ImageIcon size={15} />, hint: '视频封面与列表缩略图' },
  sprites: { label: '雪碧图', icon: <Images size={15} />, hint: '进度条预览雪碧图与切片索引' },
};

function formatScanTime(value: number | null): string {
  if (!value) return '—';
  const date = new Date(value * 1000);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString('zh-CN', { hour12: false });
}

interface StatCell {
  label: string;
  value: number;
  tone?: 'warn' | 'danger' | 'muted';
}

function StatRow({ stats }: { stats: StatCell[] }) {
  return (
    <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
      {stats.map((stat) => (
        <div key={stat.label} className="rounded-lg border border-[var(--border-light)] bg-[var(--bg-base)] px-2.5 py-2">
          <div className="text-[10px] text-[var(--text-muted)]">{stat.label}</div>
          <div
            className={`mt-0.5 text-sm font-semibold ${
              stat.tone === 'danger'
                ? 'text-[var(--danger)]'
                : stat.tone === 'warn'
                  ? 'text-[var(--warn)]'
                  : 'text-[var(--text-primary)]'
            }`}
          >
            {stat.value}
          </div>
        </div>
      ))}
    </div>
  );
}

function KindPanel({
  kind,
  status,
  busy,
  onPause,
  onResume,
  onRetry,
}: {
  kind: MediaAssetKind;
  status: MediaAssetKindStatus;
  busy: boolean;
  onPause: (kind: MediaAssetActionKind) => void;
  onResume: (kind: MediaAssetActionKind) => void;
  onRetry: (kind: MediaAssetActionKind) => void;
}) {
  const meta = KIND_META[kind];
  const stats: StatCell[] = [
    { label: '待生成', value: status.missing, tone: status.missing > 0 ? 'warn' : 'muted' },
    { label: '排队', value: status.queued },
    { label: '进行中', value: status.inflight },
    { label: '成功', value: status.succeeded },
    { label: '失败', value: status.failed, tone: status.failed > 0 ? 'danger' : 'muted' },
    { label: '已放弃', value: status.failed_permanent, tone: status.failed_permanent > 0 ? 'danger' : 'muted' },
  ];

  return (
    <div className="space-y-3 rounded-lg border border-[var(--border-light)] bg-[var(--bg-elevated)] p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[var(--accent)]">{meta.icon}</span>
        <span className="text-sm font-medium text-[var(--text-primary)]">{meta.label}</span>
        <SettingsHint>{meta.hint}</SettingsHint>
        {status.paused && (
          <span className="inline-flex items-center rounded border border-[var(--warn)]/30 bg-[var(--warn-bg)] px-1.5 py-0.5 text-[10px] text-[var(--warn)]">
            已暂停
          </span>
        )}
      </div>

      <StatRow stats={stats} />

      <div className="flex flex-wrap items-center gap-2">
        {status.paused ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => onResume(kind)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-light)] px-2.5 py-1.5 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-base)] disabled:opacity-50"
          >
            <Play size={13} /> 继续生成
          </button>
        ) : (
          <button
            type="button"
            disabled={busy}
            onClick={() => onPause(kind)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-light)] px-2.5 py-1.5 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-base)] disabled:opacity-50"
          >
            <Pause size={13} /> 暂停生成
          </button>
        )}
        <button
          type="button"
          disabled={busy || status.failed === 0}
          onClick={() => onRetry(kind)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-light)] px-2.5 py-1.5 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-base)] disabled:opacity-50"
        >
          <RotateCcw size={13} /> 重试失败项
        </button>
        <span className="ml-auto text-[10px] text-[var(--text-muted)]">最近扫描：{formatScanTime(status.last_scan_at)}</span>
      </div>

      {status.last_error && (
        <div className="flex items-start gap-2 rounded-lg border border-[var(--danger)]/20 bg-[var(--bg-base)] px-3 py-2 text-xs text-[var(--danger)]">
          <AlertTriangle size={13} className="mt-0.5 shrink-0" />
          <span className="leading-5">{status.last_error}</span>
        </div>
      )}
    </div>
  );
}

/**
 * 媒体素材治理面板。
 *
 * 降级口径：后端未挂载该路由（404）、无权限（403）或网络不可达时，
 * 不弹错误、不崩设置页，只展示一条「后端未启用该功能」的静默占位，并停止轮询。
 */
export function MediaAssetsSection() {
  const [status, setStatus] = useState<MediaAssetsStatus | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [busyKind, setBusyKind] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ tone: 'ok' | 'warn'; text: string } | null>(null);
  const mountedRef = useRef(true);

  const load = useCallback(async () => {
    try {
      const next = await fetchMediaAssetsStatus();
      if (!mountedRef.current) return;
      setStatus(next);
      setUnavailable(false);
    } catch (err) {
      if (!mountedRef.current) return;
      // 404（路由未挂载）/ 403（非管理员）/ 网络失败 / 5xx 一律按未启用处理，静默占位。
      if (err instanceof ApiError && err.status !== 404 && err.status !== 403 && err.status < 500) {
        setFeedback({ tone: 'warn', text: err.message });
        return;
      }
      setUnavailable(true);
      setStatus(null);
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    if (unavailable) return;

    void load();
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void load();
    }, POLL_INTERVAL_MS);

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') void load();
    };
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      mountedRef.current = false;
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [load, unavailable]);

  const flash = useCallback((tone: 'ok' | 'warn', text: string) => {
    setFeedback({ tone, text });
    window.setTimeout(() => setFeedback(null), 4000);
  }, []);

  const applyAction = useCallback(
    async (kind: MediaAssetActionKind, action: 'pause' | 'resume' | 'retry') => {
      setBusyKind(`${action}:${kind}`);
      try {
        const result =
          action === 'pause'
            ? await pauseMediaAssets(kind)
            : action === 'resume'
              ? await resumeMediaAssets(kind)
              : await retryMediaAssets(kind);
        if (result?.status) setStatus(result.status);
        if (action === 'retry') {
          flash('ok', `已重新排队 ${(result as { queued?: number }).queued ?? 0} 个失败项`);
        } else {
          flash('ok', action === 'pause' ? '已暂停后台生成' : '已继续后台生成');
        }
      } catch (err) {
        flash('warn', err instanceof Error ? err.message : '操作失败，请稍后重试');
      } finally {
        setBusyKind(null);
      }
    },
    [flash],
  );

  if (unavailable) {
    return (
      <div className="space-y-3">
        <SettingsSectionTitle>媒体素材治理</SettingsSectionTitle>
        <div className="rounded-lg border border-[var(--border-light)] bg-[var(--bg-base)] px-3 py-4 text-center">
          <p className="text-xs text-[var(--text-muted)]">后端未启用媒体素材治理功能，或当前版本暂不支持该面板。</p>
          <SettingsHint className="mt-1">其余设置不受影响；升级后端并挂载对应接口后，这里会显示缩略图与雪碧图的生成状态。</SettingsHint>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <SettingsSectionTitle>媒体素材治理</SettingsSectionTitle>
          <SettingsHint className="mt-1">管理视频缩略图与雪碧图的后台生成、失败重试与暂停状态。</SettingsHint>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-light)] px-2.5 py-1.5 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-base)]"
        >
          <RefreshCw size={13} /> 刷新
        </button>
      </div>

      {feedback && (
        <div
          className={`flex items-start gap-2 rounded-lg border border-[var(--border-light)] bg-[var(--bg-base)] px-3 py-2 text-xs ${
            feedback.tone === 'ok' ? 'text-[var(--success)]' : 'text-[var(--warn)]'
          }`}
        >
          <AlertTriangle size={13} className="mt-0.5 shrink-0" />
          <span className="leading-5">{feedback.text}</span>
        </div>
      )}

      {status && (
        <div className="grid gap-3 lg:grid-cols-2">
          <KindPanel
            kind="thumbnails"
            status={status.thumbnails}
            busy={busyKind !== null}
            onPause={(k) => void applyAction(k, 'pause')}
            onResume={(k) => void applyAction(k, 'resume')}
            onRetry={(k) => void applyAction(k, 'retry')}
          />
          <KindPanel
            kind="sprites"
            status={status.sprites}
            busy={busyKind !== null}
            onPause={(k) => void applyAction(k, 'pause')}
            onResume={(k) => void applyAction(k, 'resume')}
            onRetry={(k) => void applyAction(k, 'retry')}
          />
        </div>
      )}
    </div>
  );
}
