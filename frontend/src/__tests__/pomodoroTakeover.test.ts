import { describe, expect, it } from 'vitest';
import {
  assessPomodoroTakeover,
  buildPomodoroRemoteRuntimeSnapshot,
  TAKEOVER_STALE_THRESHOLD_MS,
  type PomodoroRemoteRuntimeSnapshot,
} from '../lib/pomodoroSync';
import type { PomodoroTimerState } from '../types';

const LOCAL_DEVICE = 'local-device-aaaaaaaa';

function makeRemote(overrides: Partial<{
  deviceId: string;
  status: PomodoroTimerState['status'];
  phase: PomodoroTimerState['phase'];
  timeRemaining: number;
  lastTickTimestamp: number | null;
  updatedAt: string;
}>): PomodoroRemoteRuntimeSnapshot {
  const timer: PomodoroTimerState = {
    status: overrides.status ?? 'running',
    phase: overrides.phase ?? 'work',
    timeRemaining: overrides.timeRemaining ?? 600,
    sessionsCompleted: 1,
    currentSessionId: 's-1',
    linkedTodoId: null,
  };
  const lastTick = overrides.lastTickTimestamp === undefined ? Date.now() : overrides.lastTickTimestamp;
  const snapshot = buildPomodoroRemoteRuntimeSnapshot(
    timer,
    {},
    lastTick,
    'heartbeat',
    overrides.updatedAt,
  );
  snapshot.deviceId = overrides.deviceId ?? 'other-device-bbbbbbbb';
  return snapshot;
}

describe('assessPomodoroTakeover 多设备接管判定', () => {
  it('无远端快照时返回 none，不提示接管', () => {
    const result = assessPomodoroTakeover(null, LOCAL_DEVICE);
    expect(result.status).toBe('none');
    expect(result.remoteDeviceLabel).toBeNull();
  });

  it('远端为 idle（没有在跑的运行态）时返回 none', () => {
    const remote = makeRemote({ status: 'idle' });
    const result = assessPomodoroTakeover(remote, LOCAL_DEVICE);
    expect(result.status).toBe('none');
  });

  it('远端设备就是本机时返回 local，不弹出他机提示', () => {
    const remote = makeRemote({ deviceId: LOCAL_DEVICE });
    const result = assessPomodoroTakeover(remote, LOCAL_DEVICE);
    expect(result.status).toBe('local');
    expect(result.remoteDeviceLabel).toBeNull();
  });

  it('别的设备且快照新鲜时返回 remote，带设备短码、阶段与剩余时间', () => {
    const remote = makeRemote({
      deviceId: 'other-device-bbbbbbbb',
      phase: 'short_break',
      timeRemaining: 180,
      lastTickTimestamp: Date.now(),
    });
    const result = assessPomodoroTakeover(remote, LOCAL_DEVICE);
    expect(result.status).toBe('remote');
    expect(result.remoteDeviceLabel).toBe('other-de');
    expect(result.remotePhase).toBe('short_break');
    expect(result.remoteRemaining).toBe(180);
    expect(result.stale).toBe(false);
  });

  it('lastTickTimestamp 超过阈值陈旧时返回 none 并标记 stale，避免误报', () => {
    const remote = makeRemote({
      deviceId: 'other-device-bbbbbbbb',
      lastTickTimestamp: Date.now() - TAKEOVER_STALE_THRESHOLD_MS - 10_000,
    });
    const result = assessPomodoroTakeover(remote, LOCAL_DEVICE);
    expect(result.status).toBe('none');
    expect(result.stale).toBe(true);
  });

  it('lastTickTimestamp 缺失时按 updatedAt 判断陈旧', () => {
    const remote = makeRemote({
      deviceId: 'other-device-bbbbbbbb',
      lastTickTimestamp: null,
      updatedAt: new Date(Date.now() - TAKEOVER_STALE_THRESHOLD_MS - 10_000).toISOString(),
    });
    const result = assessPomodoroTakeover(remote, LOCAL_DEVICE);
    expect(result.status).toBe('none');
    expect(result.stale).toBe(true);
  });

  it('远端缺少 deviceId 时返回 none，不做接管提示', () => {
    const remote = makeRemote({ deviceId: '' });
    const result = assessPomodoroTakeover(remote, LOCAL_DEVICE);
    expect(result.status).toBe('none');
  });
});
