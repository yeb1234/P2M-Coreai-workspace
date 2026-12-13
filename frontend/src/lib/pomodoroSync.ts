import { getUserData, hasAuthToken, setUserData } from './authApi';
import type {
  ID,
  PomodoroConfig,
  PomodoroPhase,
  PomodoroSession,
  PomodoroStatus,
  PomodoroTimerState,
} from '../types';

export const POMODORO_REMOTE_RUNTIME_KEY = 'p2m-pomodoro-runtime-v2';
export const POMODORO_REMOTE_CONFIG_KEY = 'p2m-pomodoro-config-v2';
export const POMODORO_REMOTE_HISTORY_KEY = 'p2m-pomodoro-history-v2';

export interface PomodoroRemoteRuntimeSnapshot {
  kind: 'pomodoro-runtime-v2';
  timer: PomodoroTimerState;
  activeSession: PomodoroSession | null;
  lastTickTimestamp: number | null;
  action: string;
  deviceId: string;
  updatedAt: string;
}

export interface PomodoroRemoteConfigSnapshot {
  kind: 'pomodoro-config-v2';
  config: PomodoroConfig;
  deviceId: string;
  updatedAt: string;
}

export interface PomodoroRemoteHistorySnapshot {
  kind: 'pomodoro-history-v2';
  sessions: Record<ID, PomodoroSession>;
  deviceId: string;
  updatedAt: string;
}

export interface PomodoroRemoteState {
  runtime: PomodoroRemoteRuntimeSnapshot | null;
  config: PomodoroRemoteConfigSnapshot | null;
  history: PomodoroRemoteHistorySnapshot | null;
}

const DEVICE_ID_KEY = 'p2m-device-id';

function getDeviceId(): string {
  if (typeof localStorage === 'undefined') return 'server';
  const saved = localStorage.getItem(DEVICE_ID_KEY);
  if (saved) return saved;
  const next = typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  localStorage.setItem(DEVICE_ID_KEY, next);
  return next;
}

function nowIso(): string {
  return new Date().toISOString();
}

function timestamp(value: string | number | null | undefined): number {
  if (typeof value === 'number') return Number.isFinite(value) ? value : 0;
  if (!value) return 0;
  const parsed = new Date(value).getTime();
  return Number.isFinite(parsed) ? parsed : 0;
}

function completedSessionsOnly(sessions: Record<ID, PomodoroSession>): Record<ID, PomodoroSession> {
  return Object.fromEntries(
    Object.entries(sessions).filter(([, session]) => session.completed && Boolean(session.endTime)),
  );
}

function isRuntimeSnapshot(value: unknown): value is PomodoroRemoteRuntimeSnapshot {
  const snapshot = value as PomodoroRemoteRuntimeSnapshot;
  return snapshot?.kind === 'pomodoro-runtime-v2' && Boolean(snapshot.timer) && typeof snapshot.updatedAt === 'string';
}

function isConfigSnapshot(value: unknown): value is PomodoroRemoteConfigSnapshot {
  const snapshot = value as PomodoroRemoteConfigSnapshot;
  return snapshot?.kind === 'pomodoro-config-v2' && Boolean(snapshot.config) && typeof snapshot.updatedAt === 'string';
}

function isHistorySnapshot(value: unknown): value is PomodoroRemoteHistorySnapshot {
  const snapshot = value as PomodoroRemoteHistorySnapshot;
  return snapshot?.kind === 'pomodoro-history-v2' && Boolean(snapshot.sessions) && typeof snapshot.updatedAt === 'string';
}

async function loadJson<T>(key: string, guard: (value: unknown) => value is T): Promise<T | null> {
  if (!hasAuthToken()) return null;
  try {
    const raw = await getUserData(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as unknown;
    return guard(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

const DEBOUNCE_MS = 500;
const pendingSaves = new Map<string, { value: unknown; timer: ReturnType<typeof setTimeout> }>();

async function immediateSaveJson(key: string, value: unknown): Promise<void> {
  if (!hasAuthToken()) return;
  try {
    await setUserData(key, JSON.stringify(value));
  } catch {
    // Local timer state remains authoritative when the backend is unavailable.
  }
}

function scheduleSaveJson(key: string, value: unknown): void {
  const existing = pendingSaves.get(key);
  if (existing) clearTimeout(existing.timer);
  const timer = setTimeout(() => {
    void immediateSaveJson(key, value);
    pendingSaves.delete(key);
  }, DEBOUNCE_MS);
  pendingSaves.set(key, { value, timer });
}

export function flushPendingPomodoroSaves(): void {
  for (const [key, { value, timer }] of pendingSaves) {
    clearTimeout(timer);
    void immediateSaveJson(key, value);
  }
  pendingSaves.clear();
}

if (typeof window !== 'undefined') {
  window.addEventListener('beforeunload', () => flushPendingPomodoroSaves());
}

// 保留对外兼容性（立即保存）
export async function saveJson(key: string, value: unknown): Promise<void> {
  await immediateSaveJson(key, value);
}

export function buildPomodoroRemoteRuntimeSnapshot(
  timer: PomodoroTimerState,
  sessions: Record<ID, PomodoroSession>,
  lastTickTimestamp: number | null,
  action: string,
  updatedAt = nowIso(),
): PomodoroRemoteRuntimeSnapshot {
  const activeSession = timer.currentSessionId ? sessions[timer.currentSessionId] : null;
  return {
    kind: 'pomodoro-runtime-v2',
    timer,
    activeSession: activeSession && !activeSession.completed ? activeSession : null,
    lastTickTimestamp,
    action,
    deviceId: getDeviceId(),
    updatedAt,
  };
}

export function buildPomodoroRemoteConfigSnapshot(
  config: PomodoroConfig,
  updatedAt = nowIso(),
): PomodoroRemoteConfigSnapshot {
  return {
    kind: 'pomodoro-config-v2',
    config,
    deviceId: getDeviceId(),
    updatedAt,
  };
}

export function buildPomodoroRemoteHistorySnapshot(
  sessions: Record<ID, PomodoroSession>,
  updatedAt = nowIso(),
): PomodoroRemoteHistorySnapshot {
  return {
    kind: 'pomodoro-history-v2',
    sessions: completedSessionsOnly(sessions),
    deviceId: getDeviceId(),
    updatedAt,
  };
}

export function savePomodoroRemoteRuntime(snapshot: PomodoroRemoteRuntimeSnapshot): void {
  scheduleSaveJson(POMODORO_REMOTE_RUNTIME_KEY, snapshot);
}

export function savePomodoroRemoteConfig(snapshot: PomodoroRemoteConfigSnapshot): void {
  void immediateSaveJson(POMODORO_REMOTE_CONFIG_KEY, snapshot);
}

export function savePomodoroRemoteHistory(snapshot: PomodoroRemoteHistorySnapshot): void {
  scheduleSaveJson(POMODORO_REMOTE_HISTORY_KEY, snapshot);
}

export async function loadPomodoroRemoteRuntime(): Promise<PomodoroRemoteRuntimeSnapshot | null> {
  return loadJson(POMODORO_REMOTE_RUNTIME_KEY, isRuntimeSnapshot);
}

export async function loadPomodoroRemoteConfig(): Promise<PomodoroRemoteConfigSnapshot | null> {
  return loadJson(POMODORO_REMOTE_CONFIG_KEY, isConfigSnapshot);
}

export async function loadPomodoroRemoteHistory(): Promise<PomodoroRemoteHistorySnapshot | null> {
  return loadJson(POMODORO_REMOTE_HISTORY_KEY, isHistorySnapshot);
}

export async function loadPomodoroRemoteState(): Promise<PomodoroRemoteState> {
  const [runtime, config, history] = await Promise.all([
    loadPomodoroRemoteRuntime(),
    loadPomodoroRemoteConfig(),
    loadPomodoroRemoteHistory(),
  ]);
  return { runtime, config, history };
}

export function isRemotePomodoroRuntimeNewer(
  remote: PomodoroRemoteRuntimeSnapshot,
  localUpdatedAt: string | number | null,
): boolean {
  const remoteUpdatedAt = timestamp(remote.updatedAt);
  if (!remoteUpdatedAt) return false;
  return remoteUpdatedAt > timestamp(localUpdatedAt);
}

export function isRemotePomodoroConfigNewer(
  remote: PomodoroRemoteConfigSnapshot,
  localUpdatedAt: string | number | null,
): boolean {
  return isRemotePomodoroSnapshotNewer(remote.updatedAt, localUpdatedAt);
}

export function isRemotePomodoroSnapshotNewer(
  remoteUpdatedAtValue: string,
  localUpdatedAt: string | number | null,
): boolean {
  const remoteUpdatedAt = timestamp(remoteUpdatedAtValue);
  if (!remoteUpdatedAt) return false;
  return remoteUpdatedAt > timestamp(localUpdatedAt);
}

export function mergePomodoroSessionHistories(
  localSessions: Record<ID, PomodoroSession>,
  remoteSessions: Record<ID, PomodoroSession>,
): Record<ID, PomodoroSession> {
  const merged: Record<ID, PomodoroSession> = { ...localSessions };

  Object.entries(completedSessionsOnly(remoteSessions)).forEach(([id, remoteSession]) => {
    const localSession = merged[id];
    merged[id] = {
      ...localSession,
      ...remoteSession,
      calendarEventId: remoteSession.calendarEventId || localSession?.calendarEventId || null,
    };
  });

  return merged;
}

// ─── 多设备接管判定（纯函数，便于单测） ───

/** 远端运行态超过该时长未更新，视为陈旧快照，不再提示他机在跑。 */
export const TAKEOVER_STALE_THRESHOLD_MS = 2 * 60 * 1000;

export interface PomodoroTakeoverAssessment {
  /** local：本机即当前运行设备；remote：别的设备在跑、可接管；none：无需提示。 */
  status: 'local' | 'remote' | 'none';
  remoteDeviceId: string | null;
  /** 设备标识短码（UUID 前 8 位），只用于提示展示，不回显完整 ID。 */
  remoteDeviceLabel: string | null;
  remotePhase: PomodoroPhase | null;
  remoteStatus: PomodoroStatus | null;
  remoteRemaining: number;
  /** 远端快照是否已陈旧（超过阈值未更新）。 */
  stale: boolean;
}

const NO_TAKEOVER: PomodoroTakeoverAssessment = {
  status: 'none',
  remoteDeviceId: null,
  remoteDeviceLabel: null,
  remotePhase: null,
  remoteStatus: null,
  remoteRemaining: 0,
  stale: false,
};

/** 读取本机设备 ID（与写入远端快照时使用同一套本地存储）。 */
export function getLocalPomodoroDeviceId(): string {
  return getDeviceId();
}

/**
 * 判断当前是否需要提示「另一台设备正在运行」。
 *
 * 判定状态机：
 *  1. 无远端快照 / 远端为 idle → none（没有在跑的运行态）。
 *  2. 远端 deviceId 与本机一致 → local（本机就是当前运行设备，不提示）。
 *  3. 远端 deviceId 缺失或快照陈旧（lastTickTimestamp/updatedAt 超过阈值）→ none，避免误报。
 *  4. 其余 → remote：他机在跑，给出设备短码、阶段与剩余时间，等待手动接管。
 */
export function assessPomodoroTakeover(
  remote: PomodoroRemoteRuntimeSnapshot | null,
  localDeviceId: string,
  now: number = Date.now(),
  staleThresholdMs: number = TAKEOVER_STALE_THRESHOLD_MS,
): PomodoroTakeoverAssessment {
  if (!remote || !remote.timer) return NO_TAKEOVER;
  if (remote.timer.status === 'idle') return NO_TAKEOVER;
  if (!remote.deviceId) return NO_TAKEOVER;

  if (remote.deviceId === localDeviceId) {
    return {
      ...NO_TAKEOVER,
      status: 'local',
      remoteDeviceId: remote.deviceId,
      remoteStatus: remote.timer.status,
    };
  }

  const lastActive = remote.lastTickTimestamp ?? timestamp(remote.updatedAt);
  const stale = lastActive > 0 && now - lastActive > staleThresholdMs;
  if (stale) return { ...NO_TAKEOVER, stale: true };

  return {
    status: 'remote',
    remoteDeviceId: remote.deviceId,
    remoteDeviceLabel: remote.deviceId.slice(0, 8),
    remotePhase: remote.timer.phase,
    remoteStatus: remote.timer.status,
    remoteRemaining: Math.max(0, Math.floor(remote.timer.timeRemaining || 0)),
    stale: false,
  };
}
