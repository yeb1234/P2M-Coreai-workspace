import React, { useCallback, useEffect, useState } from 'react';
import { MonitorSmartphone, Hand } from 'lucide-react';
import { usePomodoroStore } from '../../stores';
import {
  assessPomodoroTakeover,
  getLocalPomodoroDeviceId,
  loadPomodoroRemoteRuntime,
  type PomodoroRemoteRuntimeSnapshot,
} from '../../lib/pomodoroSync';
import { formatTime } from '../../lib/date';
import { PHASE_LABELS } from '../../types';

const REMOTE_POLL_INTERVAL_MS = 20_000;

/**
 * 番茄钟多设备接管提示条。
 *
 * - 后台运行态属于别的设备且未陈旧时，提示「另一台设备正在专注/休息」，
 *   展示设备短码、阶段与剩余时间。
 * - 「在这台设备接管」：先把远端运行态恢复到本机，再按现有事件级同步路径
 *   写回后台（deviceId 切到本机）；不做每秒心跳式写入。
 * - 「忽略」：仅本次会话不再提示，不持久化、不永久关闭。
 * - 提示条在计时组件上方，不打断计时显示；窄屏纵向堆叠、不溢出。
 */
export const PomodoroTakeoverBanner: React.FC = () => {
  const [remote, setRemote] = useState<PomodoroRemoteRuntimeSnapshot | null>(null);
  const [dismissed, setDismissed] = useState(false);
  const [takingOver, setTakingOver] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const snapshot = await loadPomodoroRemoteRuntime();
      setRemote(snapshot);
    } catch {
      // 同步不可用时静默：不弹错误、不阻塞番茄页。
      setRemote(null);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void refresh();
    }, REMOTE_POLL_INTERVAL_MS);

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') void refresh();
    };
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [refresh]);

  const assessment = assessPomodoroTakeover(remote, getLocalPomodoroDeviceId());

  const handleTakeover = useCallback(async () => {
    setTakingOver(true);
    try {
      // 先把远端运行态恢复到本机（沿用既有 restoreRemoteRuntime 路径），
      // 再事件级写回后台：快照 deviceId 随即变为本机，他机不再被认定为主导设备。
      await usePomodoroStore.getState().restoreRemoteRuntime();
      usePomodoroStore.getState().syncRemoteRuntime('takeover');
      setDismissed(true);
      await refresh();
    } catch {
      // 接管失败不打断页面；保留提示，用户可稍后重试。
    } finally {
      setTakingOver(false);
    }
  }, [refresh]);

  if (assessment.status !== 'remote' || dismissed) return null;

  const phaseLabel = assessment.remotePhase ? PHASE_LABELS[assessment.remotePhase] : '运行';

  return (
    <div
      role="status"
      className="flex w-full min-w-0 flex-col gap-2 rounded-lg border border-[var(--warn)]/30 bg-[var(--warn-bg)] px-3 py-2.5 sm:flex-row sm:items-center"
    >
      <div className="flex min-w-0 flex-1 items-start gap-2">
        <MonitorSmartphone size={15} className="mt-0.5 shrink-0 text-[var(--warn)]" />
        <p className="min-w-0 text-xs leading-5 text-[var(--text-primary)]">
          另一台设备正在{phaseLabel}
          {assessment.remoteDeviceLabel ? `（设备 ${assessment.remoteDeviceLabel}）` : ''}
          {assessment.remoteRemaining > 0 ? `，剩余 ${formatTime(assessment.remoteRemaining)}` : ''}
          。接管后计时将在这台设备继续。
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <button
          type="button"
          disabled={takingOver}
          onClick={() => void handleTakeover()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-2.5 py-1.5 text-xs font-medium text-white disabled:opacity-50"
        >
          <MonitorSmartphone size={13} /> {takingOver ? '接管中…' : '在这台设备接管'}
        </button>
        <button
          type="button"
          onClick={() => setDismissed(true)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-light)] px-2.5 py-1.5 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-base)]"
        >
          <Hand size={13} /> 忽略
        </button>
      </div>
    </div>
  );
};
