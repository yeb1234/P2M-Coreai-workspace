import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity, AlertTriangle, Brain, Check, ChevronRight,
  Download, Edit3, Lock, Pin, Plus, RefreshCw, RotateCcw,
  Save, Target, Trash2, Upload, UserRound, X,
} from 'lucide-react';
import { PageTitle } from '../shared';
import { useUIStore } from '../../stores';
import { IS_LITE } from '../../config/appProfile';
import {
  createMemoryItem,
  deleteMemoryItem,
  exportMemoryFile,
  fetchMemoryConflicts,
  fetchMemoryItems,
  fetchMemoryProfile,
  importMemory,
  saveMemoryProfile,
  updateMemoryItem,
  type MemoryConflict,
  type MemoryImportResult,
  type MemoryItem,
  type MemoryKind,
  type MemoryPersona,
  type MemoryProfile,
  type MemoryStatus,
} from '../../lib/memoryApi';
import {
  fetchActivePath,
  fetchGoals,
  fetchLearningProfile,
  recomputeLearningProfile,
  updateGoal,
  type LearningGoal,
  type LearningPath,
  type LearningProfileDto,
} from '../../lib/learningApi';

const KIND_LABELS: Record<string, string> = {
  fact: '事实',
  preference: '偏好',
  goal: '目标',
  constraint: '约束',
  ability: '能力',
};

const MAX_WEEKLY_HOURS = 70;

const STATUS_META: Record<MemoryStatus, { label: string; className: string }> = {
  pending: {
    label: '待确认',
    className: 'border-[color-mix(in_srgb,var(--warn)_28%,transparent)] bg-[var(--warn-bg)] text-[var(--warn)]',
  },
  confirmed: {
    label: '已确认',
    className: 'border-[color-mix(in_srgb,var(--success)_28%,transparent)] bg-[var(--success-bg)] text-[var(--success)]',
  },
  rejected: {
    label: '已否定',
    className: 'border-[var(--border-light)] bg-[var(--bg-base)] text-[var(--text-muted)]',
  },
};

const SOURCE_LABELS: Record<string, string> = {
  manual: '手动',
  inferred: '自动提取',
  chat: '对话',
};

const inputClass =
  'w-full rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-3 py-2 text-sm text-[var(--text-primary)] outline-none transition-colors placeholder:text-[var(--text-muted)] focus:border-[var(--accent)]';

function formatDate(value: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

function formatMinutes(minutes: number | null | undefined): string {
  const total = Math.max(0, Math.round(minutes || 0));
  if (total < 60) return `${total} 分钟`;
  const hours = Math.floor(total / 60);
  const rest = total % 60;
  return rest ? `${hours} 小时 ${rest} 分` : `${hours} 小时`;
}

function freshnessLabel(value: string | null): { text: string; tone: string } {
  if (!value) return { text: '永久', tone: 'text-[var(--text-muted)]' };
  const expires = new Date(value);
  if (Number.isNaN(expires.getTime())) return { text: '日期无效', tone: 'text-[var(--danger)]' };
  const days = Math.ceil((expires.getTime() - Date.now()) / 86_400_000);
  if (days < 0) return { text: '已过期', tone: 'text-[var(--danger)]' };
  if (days === 0) return { text: '今天到期', tone: 'text-[var(--warn)]' };
  if (days <= 14) return { text: `剩 ${days} 天`, tone: 'text-[var(--warn)]' };
  return { text: `剩 ${days} 天`, tone: 'text-[var(--text-muted)]' };
}

const SectionCard: React.FC<{ title: string; hint?: string; icon?: React.ReactNode; children: React.ReactNode; className?: string }> = ({
  title, hint, icon, children, className = '',
}) => (
  <section className={`rounded-xl border border-[var(--border-light)] bg-[var(--bg-elevated)] p-4 ${className}`}>
    <div className="mb-3 flex items-start gap-2">
      {icon && <span className="mt-0.5 text-[var(--accent)]">{icon}</span>}
      <div>
        <h3 className="text-sm font-semibold text-[var(--text-primary)]">{title}</h3>
        {hint && <p className="mt-0.5 text-xs leading-5 text-[var(--text-muted)]">{hint}</p>}
      </div>
    </div>
    {children}
  </section>
);

const FactCard: React.FC<{ label: string; value: string; hint: string }> = ({ label, value, hint }) => (
  <div className="rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-3 py-2.5">
    <p className="text-[11px] text-[var(--text-muted)]">{label}</p>
    <p className="mt-0.5 text-lg font-semibold text-[var(--text-primary)]">{value}</p>
    <p className="mt-0.5 text-[11px] text-[var(--text-muted)]">{hint}</p>
  </div>
);

const StatusBadge: React.FC<{ status: MemoryStatus }> = ({ status }) => {
  const meta = STATUS_META[status] ?? STATUS_META.confirmed;
  return (
    <span className={`shrink-0 rounded border px-1.5 py-0.5 text-[11px] font-medium ${meta.className}`}>
      {meta.label}
    </span>
  );
};

export const MemoryPage: React.FC = () => {
  const setActiveView = useUIStore((s) => s.setActiveView);

  const [profile, setProfile] = useState<MemoryProfile>({
    nickname: '', occupation: '', goal: '', learning_habits: '', timezone: 'Asia/Shanghai', weekly_hours: 0, language: '中文',
  });
  const [persona, setPersona] = useState<MemoryPersona>({
    tone: '简洁', proactivity: '答问', cite_sources: true, freeform: '',
  });
  const [items, setItems] = useState<MemoryItem[]>([]);
  const [goals, setGoals] = useState<LearningGoal[]>([]);
  const [activePath, setActivePath] = useState<LearningPath | null>(null);
  const [learningProfile, setLearningProfile] = useState<LearningProfileDto | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);

  const [tab, setTab] = useState<'pending' | 'confirmed' | 'rejected' | 'all'>('pending');
  const [query, setQuery] = useState('');
  const [newKind, setNewKind] = useState<MemoryKind>('fact');
  const [newContent, setNewContent] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editContent, setEditContent] = useState('');
  const [editKind, setEditKind] = useState<MemoryKind>('fact');
  const [editImportance, setEditImportance] = useState(3);
  const [editTtlDays, setEditTtlDays] = useState<number | null>(null);

  const [goalEditing, setGoalEditing] = useState(false);
  const [goalDraft, setGoalDraft] = useState({
    title: '', target_role: '', deadline: '', weekly_hours: 10, status: 'active',
  });

  const [conflictFor, setConflictFor] = useState<string | null>(null);
  const [conflicts, setConflicts] = useState<MemoryConflict[]>([]);
  const [conflictLoading, setConflictLoading] = useState(false);

  const [importOpen, setImportOpen] = useState(false);
  const [importText, setImportText] = useState('');
  const [importMode, setImportMode] = useState<'merge' | 'replace'>('merge');
  const [replaceConfirmed, setReplaceConfirmed] = useState(false);
  const [importPreview, setImportPreview] = useState<MemoryImportResult | null>(null);
  const [importBusy, setImportBusy] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const showNotice = useCallback((text: string) => {
    // 失败提示和成功提示互斥：上一次 422 的红条不能在保存成功后继续挂着。
    setError('');
    setNotice(text);
    window.setTimeout(() => setNotice(''), 2200);
  }, []);

  useEffect(() => {
    // 新的错误出现时收起旧的成功提示，避免红绿两条同时出现。
    if (error) setNotice('');
  }, [error]);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    const results = await Promise.allSettled([
      fetchMemoryProfile(),
      fetchMemoryItems(),
      fetchGoals(),
      fetchActivePath(),
      fetchLearningProfile(),
    ]);
    const [profileRes, itemRes, goalRes, pathRes, learningRes] = results;

    if (profileRes.status === 'fulfilled') {
      setProfile({ ...profileRes.value.profile });
      setPersona({ ...profileRes.value.persona });
    } else if (itemRes.status !== 'fulfilled') {
      setError(profileRes.reason instanceof Error ? profileRes.reason.message : '记忆加载失败');
    }
    if (itemRes.status === 'fulfilled') setItems(itemRes.value);
    if (goalRes.status === 'fulfilled') setGoals(goalRes.value);
    if (pathRes.status === 'fulfilled') setActivePath(pathRes.value.path);
    if (learningRes.status === 'fulfilled') setLearningProfile(learningRes.value);

    const hardFailure = profileRes.status === 'rejected' && itemRes.status === 'rejected';
    if (hardFailure) {
      setError(profileRes.reason instanceof Error ? profileRes.reason.message : '记忆加载失败');
    }
    setLoading(false);
  }, []);

  useEffect(() => { void load(); }, [load]);

  const activeGoal = useMemo(
    () => goals.find((g) => g.status === 'active') ?? goals[0] ?? null,
    [goals],
  );

  useEffect(() => {
    if (!activeGoal) return;
    setGoalDraft({
      title: activeGoal.title,
      target_role: activeGoal.target_role || '',
      deadline: activeGoal.deadline || '',
      weekly_hours: activeGoal.weekly_hours,
      status: activeGoal.status,
    });
  }, [activeGoal]);

  const counts = useMemo(() => ({
    pending: items.filter((m) => m.status === 'pending').length,
    confirmed: items.filter((m) => m.status === 'confirmed').length,
    rejected: items.filter((m) => m.status === 'rejected').length,
    all: items.length,
  }), [items]);

  const filteredItems = useMemo(() => {
    const keyword = query.trim().toLowerCase();
    return items.filter((item) => {
      if (tab !== 'all' && item.status !== tab) return false;
      if (!keyword) return true;
      return `${item.content} ${KIND_LABELS[item.kind] ?? item.kind}`.toLowerCase().includes(keyword);
    });
  }, [items, query, tab]);

  const abilityItems = useMemo(
    () => items.filter((item) => item.kind === 'ability' && item.status !== 'rejected'),
    [items],
  );

  const nextStep = activePath?.steps.find((step) => step.status !== 'done' && step.status !== 'skipped') ?? null;

  const saveIdentity = useCallback(async () => {
    const weeklyHours = Number(profile.weekly_hours);
    if (!Number.isFinite(weeklyHours) || weeklyHours < 0 || weeklyHours > MAX_WEEKLY_HOURS) {
      setError(`每周投入需在 0–${MAX_WEEKLY_HOURS} 小时之间`);
      return;
    }
    setBusy(true);
    try {
      await saveMemoryProfile(profile, persona);
      showNotice('档案已保存');
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败');
    } finally {
      setBusy(false);
    }
  }, [persona, profile, showNotice]);

  const saveGoal = useCallback(async () => {
    if (!activeGoal) return;
    const weeklyHours = Number(goalDraft.weekly_hours);
    if (!Number.isFinite(weeklyHours) || weeklyHours < 1 || weeklyHours > MAX_WEEKLY_HOURS) {
      setError(`每周投入需在 1–${MAX_WEEKLY_HOURS} 小时之间`);
      return;
    }
    setBusy(true);
    try {
      const updated = await updateGoal(activeGoal.id, {
        title: goalDraft.title.trim(),
        target_role: goalDraft.target_role.trim(),
        deadline: goalDraft.deadline,
        weekly_hours: goalDraft.weekly_hours,
        status: goalDraft.status as 'active' | 'paused' | 'done' | 'archived',
      });
      setGoals((prev) => prev.map((g) => (g.id === updated.id ? updated : g)));
      setGoalEditing(false);
      showNotice('学习目标已更新');
    } catch (err) {
      setError(err instanceof Error ? err.message : '目标保存失败');
    } finally {
      setBusy(false);
    }
  }, [activeGoal, goalDraft, showNotice]);

  const addItem = useCallback(async () => {
    const content = newContent.trim();
    if (!content) return;
    setBusy(true);
    try {
      const created = await createMemoryItem({ content, kind: newKind, importance: 3 });
      setItems((prev) => [created, ...prev]);
      setNewContent('');
      setTab('confirmed');
      showNotice('已添加并确认');
    } catch (err) {
      setError(err instanceof Error ? err.message : '添加失败');
    } finally {
      setBusy(false);
    }
  }, [newContent, newKind, showNotice]);

  const patchItem = useCallback(async (id: string, patch: Parameters<typeof updateMemoryItem>[1]) => {
    setBusy(true);
    try {
      const updated = await updateMemoryItem(id, patch);
      setItems((prev) => prev.map((m) => (m.id === id ? updated : m)));
      if (conflictFor === id) await loadConflicts(id, true);
      showNotice('已更新');
    } catch (err) {
      setError(err instanceof Error ? err.message : '更新失败');
    } finally {
      setBusy(false);
    }
  }, [conflictFor, showNotice]);

  const removeItem = useCallback(async (id: string) => {
    if (!window.confirm('删除这条记忆？删除后不会再进入对话上下文，但会保留软删除标记。')) return;
    setBusy(true);
    try {
      await deleteMemoryItem(id);
      setItems((prev) => prev.filter((m) => m.id !== id));
      if (conflictFor === id) setConflictFor(null);
      showNotice('已删除');
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除失败');
    } finally {
      setBusy(false);
    }
  }, [conflictFor, showNotice]);

  const startEdit = useCallback((item: MemoryItem) => {
    setEditingId(item.id);
    setEditContent(item.content);
    setEditKind((item.kind as MemoryKind) || 'fact');
    setEditImportance(item.importance);
    setEditTtlDays(item.expires_at ? 180 : null);
  }, []);

  const saveEdit = useCallback(async () => {
    if (!editingId) return;
    const patch: Parameters<typeof updateMemoryItem>[1] = {
      content: editContent.trim(),
      kind: editKind,
      importance: editImportance,
    };
    if (editTtlDays !== null) patch.ttl_days = editTtlDays;
    await patchItem(editingId, patch);
    setEditingId(null);
  }, [editContent, editImportance, editKind, editTtlDays, editingId, patchItem]);

  const loadConflicts = useCallback(async (id: string, force = false) => {
    if (!force && conflictFor === id) {
      setConflictFor(null);
      return;
    }
    setConflictFor(id);
    setConflictLoading(true);
    setConflicts([]);
    try {
      setConflicts(await fetchMemoryConflicts(id));
    } catch (err) {
      setError(err instanceof Error ? err.message : '冲突读取失败');
    } finally {
      setConflictLoading(false);
    }
  }, [conflictFor]);

  const handleExport = useCallback(async () => {
    setBusy(true);
    try {
      const blob = await exportMemoryFile();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `learning-memory-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      showNotice('已导出 JSON');
    } catch (err) {
      setError(err instanceof Error ? err.message : '导出失败');
    } finally {
      setBusy(false);
    }
  }, [showNotice]);

  const parseImportPayload = useCallback((): Record<string, unknown> => {
    const parsed = JSON.parse(importText) as unknown;
    if (Array.isArray(parsed)) return { items: parsed };
    if (!parsed || typeof parsed !== 'object') throw new Error('JSON 顶层必须是对象或数组');
    return parsed as Record<string, unknown>;
  }, [importText]);

  const previewImport = useCallback(async () => {
    setImportBusy(true);
    setError('');
    try {
      const preview = await importMemory({ ...parseImportPayload(), mode: importMode, dry_run: true });
      setImportPreview(preview);
    } catch (err) {
      setError(err instanceof Error ? err.message : '导入预览失败');
    } finally {
      setImportBusy(false);
    }
  }, [importMode, parseImportPayload]);

  const confirmImport = useCallback(async () => {
    if (importMode === 'replace' && !replaceConfirmed) return;
    setImportBusy(true);
    setError('');
    try {
      await importMemory({ ...parseImportPayload(), mode: importMode, dry_run: false });
      setImportOpen(false);
      setImportPreview(null);
      setImportText('');
      setReplaceConfirmed(false);
      await load();
      showNotice('导入完成');
    } catch (err) {
      setError(err instanceof Error ? err.message : '导入失败');
    } finally {
      setImportBusy(false);
    }
  }, [importMode, load, parseImportPayload, replaceConfirmed, showNotice]);

  const handleImportFile = useCallback(async (file: File | null) => {
    if (!file) return;
    try {
      setImportText(await file.text());
      setImportPreview(null);
    } catch {
      setError('文件读取失败');
    }
  }, []);

  const recompute = useCallback(async () => {
    setBusy(true);
    try {
      setLearningProfile(await recomputeLearningProfile());
      showNotice('学习事实已重算');
    } catch (err) {
      setError(err instanceof Error ? err.message : '重算失败');
    } finally {
      setBusy(false);
    }
  }, [showNotice]);

  if (loading) {
    return <div className="p-6 text-sm text-[var(--text-muted)]">正在加载学习记忆…</div>;
  }

  const tabItems: Array<{ key: typeof tab; label: string; count: number }> = [
    { key: 'pending', label: '待确认', count: counts.pending },
    { key: 'confirmed', label: '已确认', count: counts.confirmed },
    { key: 'rejected', label: '已否定', count: counts.rejected },
    { key: 'all', label: '全部', count: counts.all },
  ];

  return (
    <div className="space-y-5">
      <PageTitle
        title="学习记忆"
        subtitle="管理助手对你的了解。档案、目标、路径和学习事实来自业务数据；记忆条目可逐条确认、修改或否定。"
        icon={<Brain size={22} />}
        action={(
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void handleExport()}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-3 py-1.5 text-sm text-[var(--text-secondary)] hover:bg-[var(--bg-base)] disabled:opacity-50"
            >
              <Download size={14} /> 导出 JSON
            </button>
            <button
              type="button"
              onClick={() => { setImportOpen(true); setImportPreview(null); }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-3 py-1.5 text-sm text-[var(--text-secondary)] hover:bg-[var(--bg-base)]"
            >
              <Upload size={14} /> 导入 JSON
            </button>
          </div>
        )}
      />

      {error ? (
        <div className="flex items-start justify-between gap-3 rounded-lg border border-[color-mix(in_srgb,var(--danger)_25%,var(--border-light))] bg-[var(--danger-bg)] px-3 py-2 text-sm text-[var(--danger)]">
          <span>{error}</span>
          <button type="button" onClick={() => setError('')} aria-label="关闭错误提示"><X size={14} /></button>
        </div>
      ) : notice ? (
        <div className="flex items-start justify-between gap-3 rounded-lg border border-[color-mix(in_srgb,var(--success)_25%,var(--border-light))] bg-[var(--success-bg)] px-3 py-2 text-sm text-[var(--success)]">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice('')} aria-label="关闭成功提示"><X size={14} /></button>
        </div>
      ) : null}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="min-w-0 space-y-4">
          <SectionCard
            title="我是谁"
            hint="这是记忆的归属和称呼，不是模型推断。用户 ID 只做分区，不在这里改。"
            icon={<UserRound size={16} />}
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-xs text-[var(--text-secondary)]">
                称呼
                <input
                  className={`${inputClass} mt-1`}
                  value={profile.nickname}
                  onChange={(e) => setProfile({ ...profile, nickname: e.target.value })}
                  placeholder="希望我怎么叫你"
                />
              </label>
              <label className="text-xs text-[var(--text-secondary)]">
                身份 / 职业
                <input
                  className={`${inputClass} mt-1`}
                  value={profile.occupation}
                  onChange={(e) => setProfile({ ...profile, occupation: e.target.value })}
                  placeholder="如：转行中的后端工程师"
                />
              </label>
              <label className="text-xs text-[var(--text-secondary)]">
                时区
                <input
                  className={`${inputClass} mt-1`}
                  value={profile.timezone}
                  onChange={(e) => setProfile({ ...profile, timezone: e.target.value })}
                />
              </label>
              <label className="text-xs text-[var(--text-secondary)]">
                每周可投入（小时，上限 {MAX_WEEKLY_HOURS}）
                <input
                  className={`${inputClass} mt-1`}
                  type="number"
                  min={0}
                  max={MAX_WEEKLY_HOURS}
                  value={profile.weekly_hours}
                  onChange={(e) => setProfile({ ...profile, weekly_hours: Number(e.target.value) })}
                />
              </label>
              <label className="text-xs text-[var(--text-secondary)] sm:col-span-2">
                当前目标（一句话）
                <input
                  className={`${inputClass} mt-1`}
                  value={profile.goal}
                  onChange={(e) => setProfile({ ...profile, goal: e.target.value })}
                  placeholder="如：三个月内拿到 AI Agent 工程师 offer"
                />
              </label>
              <label className="text-xs text-[var(--text-secondary)] sm:col-span-2">
                学习习惯（可编辑）
                <textarea
                  className={`${inputClass} mt-1 resize-y`}
                  rows={2}
                  value={profile.learning_habits}
                  onChange={(e) => setProfile({ ...profile, learning_habits: e.target.value })}
                  placeholder="如：晚上 9 点后专注，每次 45 分钟；先看视频再整理笔记"
                />
              </label>
            </div>
            <div className="mt-3 grid gap-3 border-t border-[var(--border-light)] pt-3 sm:grid-cols-3">
              <label className="text-xs text-[var(--text-secondary)]">
                助手语气
                <select className={`${inputClass} mt-1`} value={persona.tone} onChange={(e) => setPersona({ ...persona, tone: e.target.value })}>
                  <option value="简洁">简洁</option>
                  <option value="详细">详细</option>
                  <option value="严厉">严厉</option>
                  <option value="温和">温和</option>
                </select>
              </label>
              <label className="text-xs text-[var(--text-secondary)]">
                主动程度
                <select className={`${inputClass} mt-1`} value={persona.proactivity} onChange={(e) => setPersona({ ...persona, proactivity: e.target.value })}>
                  <option value="答问">只答问</option>
                  <option value="反问">先反问</option>
                  <option value="主动推进">主动推进</option>
                </select>
              </label>
              <label className="flex items-end gap-2 pb-2 text-xs text-[var(--text-secondary)]">
                <input type="checkbox" checked={persona.cite_sources} onChange={(e) => setPersona({ ...persona, cite_sources: e.target.checked })} />
                回答时标注来源
              </label>
            </div>
            <div className="mt-3 flex justify-end">
              <button
                type="button"
                onClick={() => void saveIdentity()}
                disabled={busy}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-3 py-1.5 text-sm text-[var(--bg-body)] hover:bg-[var(--accent-hover)] disabled:opacity-50"
              >
                <Save size={14} /> 保存档案
              </button>
            </div>
          </SectionCard>

          <SectionCard
            title={IS_LITE ? '学习目标' : '学习目标与路径'}
            hint={IS_LITE
              ? '目标保存在 learning_goals。Lite 只做目标和记忆管理，不提供学习路径规划。'
              : '目标来自 learning_goals，路径来自 learning_paths。记忆页只做汇总和状态调整，详细规划仍在学习路径页完成。'}
            icon={<Target size={16} />}
          >
            {activeGoal ? (
              <div className="space-y-3">
                {goalEditing ? (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="text-xs text-[var(--text-secondary)] sm:col-span-2">
                      目标标题
                      <input className={`${inputClass} mt-1`} value={goalDraft.title} onChange={(e) => setGoalDraft({ ...goalDraft, title: e.target.value })} />
                    </label>
                    <label className="text-xs text-[var(--text-secondary)]">
                      目标岗位
                      <input className={`${inputClass} mt-1`} value={goalDraft.target_role} onChange={(e) => setGoalDraft({ ...goalDraft, target_role: e.target.value })} />
                    </label>
                    <label className="text-xs text-[var(--text-secondary)]">
                      截止日期
                      <input className={`${inputClass} mt-1`} type="date" value={goalDraft.deadline} onChange={(e) => setGoalDraft({ ...goalDraft, deadline: e.target.value })} />
                    </label>
                    <label className="text-xs text-[var(--text-secondary)]">
                      每周投入（上限 {MAX_WEEKLY_HOURS}）
                      <input className={`${inputClass} mt-1`} type="number" min={1} max={MAX_WEEKLY_HOURS} value={goalDraft.weekly_hours} onChange={(e) => setGoalDraft({ ...goalDraft, weekly_hours: Number(e.target.value) })} />
                    </label>
                    <label className="text-xs text-[var(--text-secondary)]">
                      状态
                      <select className={`${inputClass} mt-1`} value={goalDraft.status} onChange={(e) => setGoalDraft({ ...goalDraft, status: e.target.value })}>
                        <option value="active">进行中</option>
                        <option value="paused">暂停</option>
                        <option value="done">已完成</option>
                        <option value="archived">归档</option>
                      </select>
                    </label>
                    <div className="flex items-end gap-2 sm:col-span-2">
                      <button type="button" onClick={() => void saveGoal()} disabled={busy} className="rounded-lg bg-[var(--accent)] px-3 py-1.5 text-sm text-[var(--bg-body)] disabled:opacity-50">保存目标</button>
                      <button type="button" onClick={() => setGoalEditing(false)} className="rounded-lg border border-[var(--border-light)] px-3 py-1.5 text-sm text-[var(--text-secondary)]">取消</button>
                    </div>
                  </div>
                ) : (
                  <div className="rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] p-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-sm font-semibold text-[var(--text-primary)]">{activeGoal.title}</p>
                        <p className="mt-1 text-xs text-[var(--text-muted)]">
                          {activeGoal.target_role || '未填目标岗位'} · 截止 {formatDate(activeGoal.deadline)} · 每周 {activeGoal.weekly_hours} 小时
                        </p>
                      </div>
                      <button type="button" onClick={() => setGoalEditing(true)} className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-light)] px-2.5 py-1 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-base)]">
                        <Edit3 size={12} /> 编辑
                      </button>
                    </div>
                  </div>
                )}

                {!IS_LITE && activePath ? (
                  <div className="rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-xs text-[var(--text-muted)]">当前路径</p>
                        <p className="mt-0.5 truncate text-sm font-medium text-[var(--text-primary)]">{activePath.title}</p>
                      </div>
                      <button type="button" onClick={() => setActiveView('learning')} className="inline-flex items-center gap-1 text-xs text-[var(--accent)] hover:underline">
                        打开路径 <ChevronRight size={12} />
                      </button>
                    </div>
                    <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-[var(--bg-base)]">
                      <div className="h-full rounded-full bg-[var(--accent)]" style={{ width: `${activePath.progress.percent}%` }} />
                    </div>
                    <p className="mt-1.5 text-xs text-[var(--text-muted)]">
                      {activePath.progress.done}/{activePath.progress.total} 步 · {activePath.progress.percent}% · 下一步：{nextStep?.title || '已全部完成'}
                    </p>
                  </div>
                ) : !IS_LITE ? (
                  <div className="rounded-lg border border-dashed border-[var(--border-light)] px-3 py-3 text-sm text-[var(--text-muted)]">
                    还没有学习路径。去学习路径页生成一条，记忆页会显示进度和下一步。
                  </div>
                ) : null}
              </div>
            ) : (
              <div className="rounded-lg border border-dashed border-[var(--border-light)] px-3 py-4 text-sm text-[var(--text-muted)]">
                {IS_LITE
                  ? '还没有结构化目标。可以先保存上面的一句话目标；Lite 不提供路径生成。'
                  : '还没有结构化目标。可以先保存上面的一句话目标，或去学习路径页创建可执行路径。'}
              </div>
            )}
          </SectionCard>

          <SectionCard
            title="记忆条目"
            hint="自动提取先进入待确认；确认后才会进入对话上下文。待确认和已否定都不会被模型当成事实。"
            icon={<Brain size={16} />}
          >
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <div className="flex flex-wrap gap-1">
                {tabItems.map((entry) => (
                  <button
                    key={entry.key}
                    type="button"
                    onClick={() => setTab(entry.key)}
                    className={`rounded-lg border px-2.5 py-1 text-xs ${
                      tab === entry.key
                        ? 'border-[var(--accent)] bg-[var(--accent-bg)] text-[var(--accent)]'
                        : 'border-[var(--border-light)] bg-[var(--bg-card)] text-[var(--text-secondary)] hover:bg-[var(--bg-base)]'
                    }`}
                  >
                    {entry.label} {entry.count > 0 ? `(${entry.count})` : ''}
                  </button>
                ))}
              </div>
              <input
                className={`${inputClass} ml-auto max-w-[220px]`}
                placeholder="搜索记忆…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>

            <div className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] p-2">
              <select className="rounded-lg border border-[var(--border-light)] bg-[var(--bg-elevated)] px-2 py-1.5 text-sm text-[var(--text-primary)]" value={newKind} onChange={(e) => setNewKind(e.target.value as MemoryKind)}>
                {Object.entries(KIND_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
              <input
                className={`${inputClass} min-w-[180px] flex-1`}
                value={newContent}
                onChange={(e) => setNewContent(e.target.value)}
                placeholder="手动加一条，比如：不考虑需要长期出差的机会"
                onKeyDown={(e) => { if (e.key === 'Enter') void addItem(); }}
              />
              <button type="button" onClick={() => void addItem()} disabled={busy || !newContent.trim()} className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-light)] px-2.5 py-1.5 text-sm text-[var(--text-primary)] hover:bg-[var(--bg-base)] disabled:opacity-50">
                <Plus size={14} /> 添加
              </button>
            </div>

            <div className="space-y-2">
              {filteredItems.length === 0 && (
                <div className="rounded-lg border border-dashed border-[var(--border-light)] py-7 text-center text-sm text-[var(--text-muted)]">
                  {tab === 'pending' ? '没有待确认的记忆。对话里新提取的条目会先出现在这里。' : '这个分类下还没有条目。'}
                </div>
              )}
              {filteredItems.map((item) => {
                const status = (item.status || 'confirmed') as MemoryStatus;
                const fresh = freshnessLabel(item.expires_at);
                const isEditing = editingId === item.id;
                return (
                  <div key={item.id} className={`rounded-lg border px-3 py-2.5 ${item.pinned ? 'border-[color-mix(in_srgb,var(--accent)_28%,var(--border-light))] bg-[var(--accent-bg)]' : 'border-[var(--border-light)] bg-[var(--bg-card)]'}`}>
                    <div className="flex flex-wrap items-start gap-2">
                      <span className="mt-0.5 shrink-0 rounded bg-[var(--bg-base)] px-1.5 py-0.5 text-[11px] text-[var(--text-secondary)]">
                        {KIND_LABELS[item.kind] ?? item.kind}
                      </span>
                      <StatusBadge status={status} />
                      <div className="min-w-0 flex-1">
                        {isEditing ? (
                          <div className="space-y-2">
                            <textarea
                              className={`${inputClass} min-h-[64px] resize-y`}
                              value={editContent}
                              onChange={(e) => setEditContent(e.target.value)}
                            />
                            <div className="flex flex-wrap items-center gap-2">
                              <select className="rounded-lg border border-[var(--border-light)] bg-[var(--bg-elevated)] px-2 py-1 text-xs text-[var(--text-primary)]" value={editKind} onChange={(e) => setEditKind(e.target.value as MemoryKind)}>
                                {Object.entries(KIND_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                              </select>
                              <select className="rounded-lg border border-[var(--border-light)] bg-[var(--bg-elevated)] px-2 py-1 text-xs text-[var(--text-primary)]" value={editImportance} onChange={(e) => setEditImportance(Number(e.target.value))}>
                                {[1, 2, 3, 4, 5].map((value) => <option key={value} value={value}>重要度 {value}</option>)}
                              </select>
                              <label className="flex items-center gap-1 text-xs text-[var(--text-muted)]">
                                <input type="checkbox" checked={editTtlDays !== null} onChange={(e) => setEditTtlDays(e.target.checked ? 180 : null)} />
                                180 天后过期
                              </label>
                              <button type="button" onClick={() => void saveEdit()} disabled={busy || !editContent.trim()} className="rounded-lg bg-[var(--accent)] px-2.5 py-1 text-xs text-[var(--bg-body)] disabled:opacity-50">保存</button>
                              <button type="button" onClick={() => setEditingId(null)} className="rounded-lg border border-[var(--border-light)] px-2.5 py-1 text-xs text-[var(--text-secondary)]">取消</button>
                            </div>
                          </div>
                        ) : (
                          <p className="text-sm leading-6 text-[var(--text-primary)]">{item.content}</p>
                        )}
                        <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-[var(--text-muted)]">
                          <span>{SOURCE_LABELS[item.source] ?? item.source}</span>
                          <span>置信 {(item.confidence * 100).toFixed(0)}%</span>
                          <span className={fresh.tone}>新鲜度：{fresh.text}</span>
                          {item.hit_count > 0 && <span>被召回 {item.hit_count} 次</span>}
                          {item.source_session_id && (
                            <span title={`会话 ${item.source_session_id}${item.source_message_id ? ` / 消息 ${item.source_message_id}` : ''}`}>
                              有来源
                            </span>
                          )}
                          {item.conflict_count > 0 && (
                            <button
                              type="button"
                              onClick={() => void loadConflicts(item.id)}
                              className="inline-flex items-center gap-1 rounded border border-[color-mix(in_srgb,var(--warn)_28%,transparent)] bg-[var(--warn-bg)] px-1.5 py-0.5 text-[var(--warn)]"
                            >
                              <AlertTriangle size={10} /> {item.conflict_count} 条可能冲突
                            </button>
                          )}
                        </div>
                      </div>

                      <div className="flex shrink-0 flex-wrap items-center gap-0.5">
                        {!isEditing && (
                          <button type="button" onClick={() => startEdit(item)} title="编辑" aria-label="编辑记忆" className="rounded p-1 text-[var(--text-muted)] hover:bg-[var(--bg-base)] hover:text-[var(--text-primary)]">
                            <Edit3 size={13} />
                          </button>
                        )}
                        {status === 'pending' && (
                          <button type="button" onClick={() => void patchItem(item.id, { status: 'confirmed' })} title="确认" aria-label="确认记忆" className="rounded p-1 text-[var(--success)] hover:bg-[var(--success-bg)]">
                            <Check size={14} />
                          </button>
                        )}
                        {status !== 'rejected' ? (
                          <button type="button" onClick={() => void patchItem(item.id, { status: 'rejected' })} title="否定" aria-label="否定记忆" className="rounded p-1 text-[var(--text-muted)] hover:bg-[var(--danger-bg)] hover:text-[var(--danger)]">
                            <X size={14} />
                          </button>
                        ) : (
                          <button type="button" onClick={() => void patchItem(item.id, { status: 'confirmed' })} title="恢复" aria-label="恢复记忆" className="rounded p-1 text-[var(--text-muted)] hover:bg-[var(--success-bg)] hover:text-[var(--success)]">
                            <RotateCcw size={13} />
                          </button>
                        )}
                        <button type="button" onClick={() => void patchItem(item.id, { pinned: !item.pinned })} title={item.pinned ? '取消锁定' : '锁定'} aria-label={item.pinned ? '取消锁定' : '锁定记忆'} className="rounded p-1 text-[var(--text-muted)] hover:bg-[var(--bg-base)] hover:text-[var(--text-primary)]">
                          {item.pinned ? <Lock size={13} /> : <Pin size={13} />}
                        </button>
                        <button type="button" onClick={() => void removeItem(item.id)} title="删除" aria-label="删除记忆" className="rounded p-1 text-[var(--text-muted)] hover:bg-[var(--danger-bg)] hover:text-[var(--danger)]">
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </div>

                    {conflictFor === item.id && (
                      <div className="mt-2 rounded-lg border border-[color-mix(in_srgb,var(--warn)_22%,var(--border-light))] bg-[var(--warn-bg)] p-2.5">
                        <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-[var(--warn)]">
                          <AlertTriangle size={12} /> 可能冲突的条目
                        </div>
                        {conflictLoading && <p className="text-xs text-[var(--text-muted)]">读取中…</p>}
                        {!conflictLoading && conflicts.length === 0 && <p className="text-xs text-[var(--text-muted)]">没有发现冲突。</p>}
                        <div className="space-y-1.5">
                          {conflicts.map((conflict) => (
                            <div key={conflict.id} className="rounded border border-[var(--border-light)] bg-[var(--bg-card)] px-2 py-1.5">
                              <p className="text-xs text-[var(--text-primary)]">{conflict.content}</p>
                              <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-muted)]">
                                <span>{conflict.reason}</span>
                                <span>相似 {(conflict.similarity * 100).toFixed(0)}%</span>
                                <button type="button" onClick={() => void patchItem(conflict.id, { status: 'rejected' })} className="text-[var(--danger)] hover:underline">否定这条</button>
                                <button type="button" onClick={() => startEdit(item)} className="text-[var(--accent)] hover:underline">改当前条目</button>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </SectionCard>
        </div>

        <aside className="min-w-0 space-y-4">
          <SectionCard
            title="学习事实"
            hint="来自观看事件、笔记和路径记录，是派生数据，不建议手改。看到过期数字可以重算。"
            icon={<Activity size={16} />}
          >
            {learningProfile ? (
              <>
                <div className="grid grid-cols-2 gap-2">
                  <FactCard label="累计观看" value={formatMinutes(learningProfile.total_watch_minutes)} hint={`${learningProfile.videos_started} 个视频`} />
                  <FactCard label="完成率" value={`${Math.round(learningProfile.completion_rate * 100)}%`} hint={`${learningProfile.videos_completed} 个完成`} />
                  <FactCard label="单次专注" value={`${learningProfile.avg_session_minutes} 分`} hint="按播放会话聚合" />
                  <FactCard label="连续学习" value={`${learningProfile.streak_days} 天`} hint={`近 30 天活跃 ${learningProfile.active_days_30d} 天`} />
                </div>
                {learningProfile.active_hours && Object.keys(learningProfile.active_hours).length > 0 && (
                  <p className="mt-2 text-xs text-[var(--text-muted)]">
                    最常学习时段：
                    {Object.entries(learningProfile.active_hours)
                      .sort((a, b) => b[1] - a[1])
                      .slice(0, 3)
                      .map(([hour]) => `${hour} 点`)
                      .join('、')}
                  </p>
                )}
                <div className="mt-2 flex items-center justify-between gap-2">
                  <p className="text-[11px] text-[var(--text-muted)]">最近计算：{formatDate(learningProfile.computed_at)}</p>
                  <button type="button" onClick={() => void recompute()} disabled={busy} className="inline-flex items-center gap-1 text-xs text-[var(--accent)] hover:underline disabled:opacity-50">
                    <RefreshCw size={11} /> 重算
                  </button>
                </div>
              </>
            ) : (
              <p className="text-sm text-[var(--text-muted)]">还没有可用的学习事实。</p>
            )}
          </SectionCard>

          <SectionCard
            title="擅长范围"
            hint="能力条目来自记忆和目标的技能清单。这里不新建技能表，先跟着记忆条目的确认/否定走。"
            icon={<Target size={16} />}
          >
            <div className="flex flex-wrap gap-1.5">
              {abilityItems.length === 0 && <p className="text-sm text-[var(--text-muted)]">还没有能力条目。可以在记忆条目里选「能力」手动添加。</p>}
              {abilityItems.map((item) => (
                <span key={item.id} className={`rounded-full border px-2 py-1 text-xs ${item.status === 'pending' ? 'border-[var(--warn)]/30 bg-[var(--warn-bg)] text-[var(--warn)]' : 'border-[var(--border-light)] bg-[var(--bg-card)] text-[var(--text-secondary)]'}`}>
                  {item.content}
                </span>
              ))}
            </div>
            {activeGoal?.skills && activeGoal.skills.length > 0 && (
              <div className="mt-3 border-t border-[var(--border-light)] pt-2">
                <p className="mb-1 text-[11px] text-[var(--text-muted)]">目标技能</p>
                <div className="flex flex-wrap gap-1.5">
                  {activeGoal.skills.map((skill, index) => {
                    const text = typeof skill === 'string' ? skill : String((skill as { skill?: string }).skill || `技能 ${index + 1}`);
                    return <span key={`${text}-${index}`} className="rounded-full bg-[var(--bg-base)] px-2 py-1 text-xs text-[var(--text-secondary)]">{text}</span>;
                  })}
                </div>
              </div>
            )}
          </SectionCard>
        </aside>
      </div>

      {importOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4" role="dialog" aria-modal="true" aria-label="导入记忆 JSON">
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-[var(--border-light)] bg-[var(--bg-elevated)] p-5 shadow-xl">
            <div className="mb-3 flex items-start justify-between gap-3">
              <div>
                <h3 className="text-base font-semibold text-[var(--text-primary)]">导入记忆 JSON</h3>
                <p className="mt-1 text-xs text-[var(--text-muted)]">先预览再写入。覆盖模式会把文件里没有的现有记忆软删除。</p>
              </div>
              <button type="button" onClick={() => setImportOpen(false)} aria-label="关闭导入" className="rounded p-1 text-[var(--text-muted)] hover:bg-[var(--bg-base)]"><X size={16} /></button>
            </div>

            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <input ref={fileInputRef} type="file" accept=".json,application/json" className="hidden" onChange={(e) => void handleImportFile(e.target.files?.[0] ?? null)} />
                <button type="button" onClick={() => fileInputRef.current?.click()} className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-light)] px-2.5 py-1.5 text-sm text-[var(--text-secondary)] hover:bg-[var(--bg-base)]">
                  <Upload size={13} /> 选择文件
                </button>
                <span className="text-xs text-[var(--text-muted)]">或直接粘贴 JSON</span>
              </div>
              <textarea
                className={`${inputClass} min-h-[180px] resize-y font-mono text-xs`}
                value={importText}
                onChange={(e) => { setImportText(e.target.value); setImportPreview(null); }}
                placeholder='{"schema":"p2-learning-memory","version":1,"items":[...]}'
              />
              <div className="flex flex-wrap items-center gap-3 text-sm text-[var(--text-secondary)]">
                <label className="flex items-center gap-1.5"><input type="radio" checked={importMode === 'merge'} onChange={() => { setImportMode('merge'); setImportPreview(null); }} /> 合并</label>
                <label className="flex items-center gap-1.5"><input type="radio" checked={importMode === 'replace'} onChange={() => { setImportMode('replace'); setImportPreview(null); }} /> 覆盖</label>
                {importMode === 'replace' && (
                  <label className="flex items-center gap-1.5 text-[var(--danger)]"><input type="checkbox" checked={replaceConfirmed} onChange={(e) => setReplaceConfirmed(e.target.checked)} /> 我确认软删除文件外的现有记忆</label>
                )}
              </div>
              {importPreview && (
                <div className="rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] p-3 text-sm">
                  <p className="text-[var(--text-primary)]">
                    预览：新增 {importPreview.summary.created} 条，更新 {importPreview.summary.updated} 条，
                    删除 {importPreview.summary.deleted} 条，冲突 {importPreview.summary.conflicts} 条。
                  </p>
                  {importPreview.items && importPreview.items.length > 0 && (
                    <div className="mt-2 max-h-36 overflow-y-auto text-xs text-[var(--text-secondary)]">
                      {importPreview.items.slice(0, 50).map((item) => (
                        <div key={`${item.index}-${item.id ?? 'new'}`} className="border-t border-[var(--border-light)] py-1 first:border-0">
                          [{item.action === 'create' ? '新增' : '更新'}] {item.content}
                          {item.conflict_ids.length > 0 && <span className="ml-1 text-[var(--warn)]">· {item.conflict_ids.length} 条冲突</span>}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
              <div className="flex flex-wrap justify-end gap-2">
                <button type="button" onClick={() => void previewImport()} disabled={importBusy || !importText.trim()} className="rounded-lg border border-[var(--border-light)] px-3 py-1.5 text-sm text-[var(--text-secondary)] hover:bg-[var(--bg-base)] disabled:opacity-50">
                  {importBusy ? '预览中…' : '预览导入'}
                </button>
                <button type="button" onClick={() => void confirmImport()} disabled={importBusy || !importPreview || (importMode === 'replace' && !replaceConfirmed)} className="rounded-lg bg-[var(--accent)] px-3 py-1.5 text-sm text-[var(--bg-body)] disabled:opacity-50">
                  确认导入
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default MemoryPage;
