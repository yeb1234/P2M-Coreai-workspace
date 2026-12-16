import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Briefcase,
  Building2,
  CalendarClock,
  CalendarDays,
  CheckCircle2,
  Clock3,
  MapPin,
  Pencil,
  Phone,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  Star,
  Trash2,
  UserRound,
  Video,
  XCircle,
} from 'lucide-react';
import { ConfirmDialog, Modal } from '../shared';
import type { GeneratedInterviewJD } from '../../data/interview/types';
import { fetchLatestInterviewPlanJob } from '../../lib/interviewApi';
import {
  MEETING_MODE_OPTIONS,
  REVIEW_RESULT_OPTIONS,
  ROUND_OPTIONS,
  createInterviewSchedule,
  deleteInterviewSchedule,
  fetchInterviewSchedules,
  nextRoundType,
  saveInterviewReview,
  syncInterviewScheduleCalendar,
  updateInterviewSchedule,
  type InterviewMeetingMode,
  type InterviewReviewResult,
  type InterviewRoundType,
  type InterviewSchedule,
  type InterviewScheduleInput,
} from '../../lib/interviewScheduleApi';
import { userScopedStorage } from '../../lib/userScopedStorage';
import { useScheduleStore } from '../../stores/scheduleStore';
import { useUIStore } from '../../stores/uiStore';
import './InterviewScheduleTab.css';

const PLAN_STORAGE_KEY = 'p2.interview.plan.v1';
const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
const MAX_JD_LENGTH = 12000;

type FilterKey = 'all' | 'upcoming' | 'needs_review' | 'reviewed' | 'cancelled';

interface FormState {
  initial?: InterviewSchedule;
  seed?: Partial<InterviewScheduleInput>;
}

function errText(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

function pad2(value: number): string {
  return String(value).padStart(2, '0');
}

function formatLocalInputValue(date: Date): string {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}T${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

/** 后端存的是本地 naive ISO 字符串，这里统一转成 datetime-local 可直接编辑的值。 */
function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (!Number.isFinite(date.getTime())) return '';
  return formatLocalInputValue(date);
}

function fromLocalInput(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return '';
  return trimmed.length === 16 ? `${trimmed}:00` : trimmed;
}

function defaultScheduledInput(): string {
  const date = new Date(Date.now() + 2 * 60 * 60 * 1000);
  date.setMinutes(Math.ceil(date.getMinutes() / 30) * 30, 0, 0);
  return formatLocalInputValue(date);
}

function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '时间待定';
  const date = new Date(iso);
  if (!Number.isFinite(date.getTime())) return iso;
  const now = new Date();
  const yearPrefix = date.getFullYear() === now.getFullYear() ? '' : `${date.getFullYear()}年`;
  return `${yearPrefix}${date.getMonth() + 1}月${date.getDate()}日 ${WEEKDAYS[date.getDay()]} ${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

function formatTimeOnly(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (!Number.isFinite(date.getTime())) return '';
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

function relativeDayLabel(iso: string): string {
  const date = new Date(iso);
  if (!Number.isFinite(date.getTime())) return '';
  const startOfDay = (value: Date) => new Date(value.getFullYear(), value.getMonth(), value.getDate()).getTime();
  const days = Math.round((startOfDay(date) - startOfDay(new Date())) / 86400000);
  if (days === 0) return '今天';
  if (days === 1) return '明天';
  if (days === 2) return '后天';
  if (days > 2) return `${days} 天后`;
  if (days === -1) return '昨天';
  return `已过 ${Math.abs(days)} 天`;
}

async function refreshCalendarStore(): Promise<void> {
  try {
    await useScheduleStore.getState().loadItems();
  } catch {
    /* 周历缓存刷新失败不影响安排保存本身，切到周历页面时还会重新拉一次 */
  }
}

function buildPrepHints(schedule: InterviewSchedule): string[] {
  const hints: string[] = [];
  if (schedule.hasBoss) {
    hints.push('老板在场：准备 1 分钟职业动机、薪资期望与到岗时间，回答先给结论。');
  }
  if (schedule.hasSeniorLeader) {
    hints.push('高层领导在场：准备业务价值、成本与风险的一页话术，少陷进纯实现细节。');
  }
  if (schedule.roundType === 'second' || schedule.roundType === 'third' || schedule.roundType === 'final') {
    hints.push('中高轮次：回看上一轮复盘里的薄弱题，准备架构取舍、指标归因与追问链路。');
  } else if (schedule.roundType === 'first') {
    hints.push('一面：把项目主线压成「背景-动作-结果-指标」，同时准备核心原理与基础题。');
  } else if (schedule.roundType === 'hr') {
    hints.push('HR 面：准备离职原因/求职动机、稳定性、薪资期望与反问，回答保持一致口径。');
  }
  if (schedule.meetingMode === 'video') {
    hints.push('视频面试：提前 10 分钟测网络/摄像头，关通知，桌面只留简历和纸笔。');
  } else if (schedule.meetingMode === 'onsite') {
    hints.push('现场面试：预留 30 分钟路程，带纸质简历/作品集，提前 10 分钟到。');
  } else if (schedule.meetingMode === 'phone') {
    hints.push('电话面试：找安静且信号稳定的地方，提前充电，准备纸笔记录追问。');
  }
  if (schedule.jdText.trim()) {
    hints.push('JD 已关联：从 JD 里挑 3 条核心要求，各配一段自己的项目证据。');
  }
  return hints.slice(0, 3);
}

function buildFollowUpTip(schedule: InterviewSchedule): string {
  const result = schedule.review?.result;
  if (result === 'passed') {
    return '已通过：建议 24 小时内推进下一轮安排，并把本轮被问到的题补进复盘清单。';
  }
  if (result === 'pending') {
    return '等通知：48–72 小时未收到反馈可礼貌跟进；先补上待强项，避免下一轮重复失分。';
  }
  if (result === 'rejected') {
    return '未通过：把「答得不好」的题加入题库二刷，保留可复用问题，不否定整段准备。';
  }
  if (result === 'withdrawn') {
    return '未参加：记录改约/放弃原因；需要时可恢复安排或重新建一条。';
  }
  return '';
}

function reviewAssistantTip(result: InterviewReviewResult): string {
  if (result === 'passed') return '通过后：整理本轮被问到的题 → 24 小时内安排下一轮 → 发一条简短感谢/确认消息。';
  if (result === 'pending') return '等通知期间：把待补强项写具体，设定跟进日期，避免只留一句「等消息」。';
  if (result === 'rejected') return '未通过：重点写清哪道题没答好、下次怎么答；把题目加入题库复习。';
  return '未参加：记录是改约、放弃还是其他原因，方便后续判断是否恢复安排。';
}

function resultTone(result: InterviewReviewResult): string {
  if (result === 'passed') return 'is-success';
  if (result === 'rejected') return 'is-danger';
  if (result === 'pending') return 'is-warn';
  return 'is-muted';
}

function sortSchedules(list: InterviewSchedule[]): InterviewSchedule[] {
  const rank = (item: InterviewSchedule): number => {
    if (item.status === 'scheduled' && !item.isPast) return 0;
    if (item.needsReview) return 1;
    if (item.status === 'cancelled') return 3;
    return 2;
  };
  return [...list].sort((a, b) => {
    const diff = rank(a) - rank(b);
    if (diff !== 0) return diff;
    const aTime = new Date(a.scheduledAt).getTime();
    const bTime = new Date(b.scheduledAt).getTime();
    return rank(a) === 0 ? aTime - bTime : bTime - aTime;
  });
}

/* ── 新建 / 编辑安排弹窗 ─────────────────────────────────────── */

interface ScheduleFormModalProps {
  initial?: InterviewSchedule;
  seed?: Partial<InterviewScheduleInput>;
  onClose: () => void;
  onSaved: (schedule: InterviewSchedule, isEdit: boolean) => void;
}

const ScheduleFormModal: React.FC<ScheduleFormModalProps> = ({ initial, seed, onClose, onSaved }) => {
  const [company, setCompany] = useState(initial?.company ?? seed?.company ?? '');
  const [role, setRole] = useState(initial?.role ?? seed?.role ?? '');
  const [salary, setSalary] = useState(initial?.salary ?? seed?.salary ?? '');
  const [jdText, setJdText] = useState(initial?.jdText ?? seed?.jdText ?? '');
  const [jdJobId, setJdJobId] = useState<string | null>(initial?.jdJobId ?? seed?.jdJobId ?? null);
  const [roundType, setRoundType] = useState<InterviewRoundType>(initial?.roundType ?? seed?.roundType ?? 'first');
  const [roundNote, setRoundNote] = useState(initial?.roundNote ?? seed?.roundNote ?? '');
  const [hasSeniorLeader, setHasSeniorLeader] = useState(initial?.hasSeniorLeader ?? seed?.hasSeniorLeader ?? false);
  const [hasBoss, setHasBoss] = useState(initial?.hasBoss ?? seed?.hasBoss ?? false);
  const [interviewerNames, setInterviewerNames] = useState(initial?.interviewerNames ?? seed?.interviewerNames ?? '');
  const [meetingMode, setMeetingMode] = useState<InterviewMeetingMode>(initial?.meetingMode ?? seed?.meetingMode ?? 'video');
  const [location, setLocation] = useState(initial?.location ?? seed?.location ?? '');
  const [scheduledAt, setScheduledAt] = useState(() => (
    initial ? toLocalInput(initial.scheduledAt) : (seed?.scheduledAt ? toLocalInput(seed.scheduledAt) : defaultScheduledInput())
  ));
  const [durationMinutes, setDurationMinutes] = useState(initial?.durationMinutes ?? seed?.durationMinutes ?? 60);
  const [notes, setNotes] = useState(initial?.notes ?? seed?.notes ?? '');
  const [saving, setSaving] = useState(false);
  const [importing, setImporting] = useState(false);
  const [formError, setFormError] = useState('');
  const [importNotice, setImportNotice] = useState('');

  const handleImportJD = async () => {
    if (importing) return;
    setImporting(true);
    setFormError('');
    setImportNotice('');
    try {
      const { job } = await fetchLatestInterviewPlanJob<GeneratedInterviewJD>('jd');
      const jd = job && job.status === 'done' && job.result && typeof job.result.jd === 'string'
        ? job.result.jd.trim()
        : '';
      if (!jd) {
        setFormError('还没有已生成的 JD。请先到「AI 面试计划」里生成 JD，再回来关联。');
        return;
      }
      setJdText(jd);
      setJdJobId(job!.id);
      const filled: string[] = [];
      try {
        const raw = userScopedStorage.getItem(PLAN_STORAGE_KEY);
        if (raw) {
          const parsed = JSON.parse(raw) as Record<string, unknown>;
          if (!company.trim() && typeof parsed.company === 'string' && parsed.company.trim()) {
            setCompany(parsed.company.trim());
            filled.push('公司');
          }
          if (!role.trim() && typeof parsed.role === 'string' && parsed.role.trim()) {
            setRole(parsed.role.trim());
            filled.push('岗位');
          }
          if (!salary.trim() && typeof parsed.salary === 'string' && parsed.salary.trim()) {
            setSalary(parsed.salary.trim());
            filled.push('薪资');
          }
        }
      } catch {
        /* 本地计划表单损坏时只带入 JD 文本即可 */
      }
      setImportNotice(filled.length
        ? `已带入最近生成的 JD，并补全：${filled.join('、')}。`
        : `已带入最近生成的 JD（${jd.length} 字符）。`);
    } catch (error) {
      setFormError(errText(error, '读取最近生成的 JD 失败，请重试。'));
    } finally {
      setImporting(false);
    }
  };

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (saving) return;
    const cleanCompany = company.trim();
    const cleanRole = role.trim();
    if (!cleanCompany) {
      setFormError('请填写公司名称。');
      return;
    }
    if (!cleanRole) {
      setFormError('请填写岗位名称。');
      return;
    }
    const start = fromLocalInput(scheduledAt);
    if (!start || !Number.isFinite(new Date(start).getTime())) {
      setFormError('请选择有效的面试日期和时间。');
      return;
    }
    const duration = Number(durationMinutes);
    if (!Number.isFinite(duration) || duration < 15 || duration > 480) {
      setFormError('面试时长需在 15 到 480 分钟之间。');
      return;
    }
    const payload: InterviewScheduleInput = {
      company: cleanCompany,
      role: cleanRole,
      salary: salary.trim(),
      jdText: jdText.trim(),
      jdJobId,
      roundType,
      roundNote: roundNote.trim(),
      hasSeniorLeader,
      hasBoss,
      interviewerNames: interviewerNames.trim(),
      meetingMode,
      location: location.trim(),
      scheduledAt: start,
      durationMinutes: Math.round(duration),
      notes: notes.trim(),
    };
    setSaving(true);
    setFormError('');
    try {
      const saved = initial
        ? await updateInterviewSchedule(initial.id, payload)
        : await createInterviewSchedule(payload);
      await refreshCalendarStore();
      setSaving(false);
      onSaved(saved, Boolean(initial));
    } catch (error) {
      setFormError(errText(error, '保存面试安排失败，请重试。'));
      setSaving(false);
    }
  };

  return (
    <Modal
      isOpen
      onClose={() => { if (!saving) onClose(); }}
      title={initial ? '编辑面试安排' : (seed ? '安排下一轮面试' : '新建面试安排')}
      maxWidth="max-w-3xl"
    >
      <form className="is-form" onSubmit={handleSubmit}>
        <div className="is-form-grid">
          <label className="is-field">
            <span>公司 <em>*</em></span>
            <input
              value={company}
              onChange={(event) => setCompany(event.target.value)}
              maxLength={120}
              placeholder="例如：示例智能科技"
              autoFocus
            />
          </label>
          <label className="is-field">
            <span>岗位 <em>*</em></span>
            <input
              value={role}
              onChange={(event) => setRole(event.target.value)}
              maxLength={120}
              placeholder="例如：AI Agent FDE 工程师"
            />
          </label>
          <label className="is-field">
            <span>薪资</span>
            <input
              value={salary}
              onChange={(event) => setSalary(event.target.value)}
              maxLength={60}
              placeholder="例如：25-35K · 13 薪"
            />
          </label>
          <label className="is-field">
            <span>面试轮次</span>
            <select value={roundType} onChange={(event) => setRoundType(event.target.value as InterviewRoundType)}>
              {ROUND_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
          </label>
          <label className="is-field">
            <span>轮次备注</span>
            <input
              value={roundNote}
              onChange={(event) => setRoundNote(event.target.value)}
              maxLength={80}
              placeholder="例如：技术交叉面 / 交叉 HR 面"
            />
          </label>
          <label className="is-field">
            <span>面试官</span>
            <input
              value={interviewerNames}
              onChange={(event) => setInterviewerNames(event.target.value)}
              maxLength={240}
              placeholder="姓名或称呼，用顿号分隔"
            />
          </label>
        </div>

        <div className="is-jd-block">
          <div className="is-jd-head">
            <div>
              <strong>关联 JD</strong>
              <span className="is-hint">可粘贴 JD，也可读取「AI 面试计划」最近生成的 JD 快照。</span>
            </div>
            <button
              type="button"
              className="is-btn is-btn-soft"
              onClick={() => { void handleImportJD(); }}
              disabled={importing || saving}
            >
              {importing ? <RefreshCw size={13} className="is-spin" /> : <Sparkles size={13} />}
              {importing ? '读取中…' : '读取最近生成的 JD'}
            </button>
          </div>
          <textarea
            value={jdText}
            onChange={(event) => setJdText(event.target.value)}
            rows={6}
            maxLength={MAX_JD_LENGTH}
            placeholder="粘贴岗位 JD（职责、要求、加分项）…"
          />
          <div className="is-jd-foot">
            <span>{jdText.length} / {MAX_JD_LENGTH} 字符</span>
            {jdJobId && <span>已关联 AI JD 任务 #{jdJobId.slice(0, 8)}</span>}
          </div>
          {importNotice && <div className="is-inline-ok" role="status">{importNotice}</div>}
        </div>

        <div className="is-form-grid is-form-grid-time">
          <label className="is-field">
            <span>面试日期与时间</span>
            <input
              type="datetime-local"
              value={scheduledAt}
              onChange={(event) => setScheduledAt(event.target.value)}
            />
          </label>
          <label className="is-field">
            <span>时长（分钟）</span>
            <input
              type="number"
              min={15}
              max={480}
              step={5}
              value={durationMinutes}
              onChange={(event) => setDurationMinutes(Number(event.target.value) || 0)}
            />
          </label>
          <label className="is-field">
            <span>面试形式</span>
            <select value={meetingMode} onChange={(event) => setMeetingMode(event.target.value as InterviewMeetingMode)}>
              {MEETING_MODE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
          </label>
          <label className="is-field">
            <span>地点 / 会议链接</span>
            <input
              value={location}
              onChange={(event) => setLocation(event.target.value)}
              maxLength={300}
              placeholder="例如：深圳南山科技园 / 腾讯会议链接"
            />
          </label>
        </div>

        <div className="is-check-row">
          <label className={`is-check-pill ${hasSeniorLeader ? 'is-on' : ''}`}>
            <input
              type="checkbox"
              checked={hasSeniorLeader}
              onChange={(event) => setHasSeniorLeader(event.target.checked)}
            />
            <span>高层领导出席</span>
          </label>
          <label className={`is-check-pill ${hasBoss ? 'is-on' : ''}`}>
            <input
              type="checkbox"
              checked={hasBoss}
              onChange={(event) => setHasBoss(event.target.checked)}
            />
            <span>老板出席</span>
          </label>
          <span className="is-sync-note">
            <CalendarDays size={13} /> 保存后自动同步为周历时间块；取消/删除时自动移除。
          </span>
        </div>

        <label className="is-field is-field-full">
          <span>备注</span>
          <textarea
            value={notes}
            onChange={(event) => setNotes(event.target.value)}
            rows={2}
            maxLength={4000}
            placeholder="例如：带作品集、需要准备英文自我介绍、停车信息…"
          />
        </label>

        {formError && (
          <div className="is-alert is-alert-error" role="alert">
            <AlertTriangle size={15} />
            <span>{formError}</span>
          </div>
        )}

        <div className="is-form-actions">
          <button type="button" className="is-btn is-btn-ghost" onClick={onClose} disabled={saving}>
            取消
          </button>
          <button type="submit" className="is-btn is-btn-primary" disabled={saving || importing}>
            {saving ? <RefreshCw size={14} className="is-spin" /> : <CheckCircle2 size={14} />}
            {saving ? '保存中…' : (initial ? '保存修改' : '保存并同步周历')}
          </button>
        </div>
      </form>
    </Modal>
  );
};

/* ── 复盘弹窗 ──────────────────────────────────────────────── */

interface ReviewModalProps {
  schedule: InterviewSchedule;
  onClose: () => void;
  onSaved: (schedule: InterviewSchedule) => void;
}

const RatingInput: React.FC<{
  label: string;
  value: number | null;
  onChange: (value: number | null) => void;
}> = ({ label, value, onChange }) => (
  <div className="is-rating">
    <span className="is-field-label">{label}</span>
    <div className="is-stars" role="group" aria-label={label}>
      {[1, 2, 3, 4, 5].map((score) => (
        <button
          key={score}
          type="button"
          className={`is-star ${value != null && score <= value ? 'is-on' : ''}`}
          aria-label={`${label} ${score} 星`}
          aria-pressed={value === score}
          onClick={() => onChange(value === score ? null : score)}
        >
          ★
        </button>
      ))}
      <span className="is-rating-value">{value ? `${value} / 5` : '未评分'}</span>
    </div>
  </div>
);

const ReviewModal: React.FC<ReviewModalProps> = ({ schedule, onClose, onSaved }) => {
  const existing = schedule.review;
  const [result, setResult] = useState<InterviewReviewResult>(existing?.result ?? 'pending');
  const [overallRating, setOverallRating] = useState<number | null>(existing?.overallRating ?? null);
  const [difficultyRating, setDifficultyRating] = useState<number | null>(existing?.difficultyRating ?? null);
  const [questionsAsked, setQuestionsAsked] = useState(existing?.questionsAsked ?? '');
  const [wentWell, setWentWell] = useState(existing?.wentWell ?? '');
  const [wentPoorly, setWentPoorly] = useState(existing?.wentPoorly ?? '');
  const [interviewerFeedback, setInterviewerFeedback] = useState(existing?.interviewerFeedback ?? '');
  const [nextActions, setNextActions] = useState(existing?.nextActions ?? '');
  const [followUpAt, setFollowUpAt] = useState(existing?.followUpAt ? toLocalInput(existing.followUpAt) : '');
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState('');

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setFormError('');
    try {
      const saved = await saveInterviewReview(schedule.id, {
        result,
        overallRating,
        difficultyRating,
        questionsAsked: questionsAsked.trim(),
        wentWell: wentWell.trim(),
        wentPoorly: wentPoorly.trim(),
        interviewerFeedback: interviewerFeedback.trim(),
        nextActions: nextActions.trim(),
        followUpAt: followUpAt.trim() ? fromLocalInput(followUpAt) : null,
      });
      await refreshCalendarStore();
      setSaving(false);
      onSaved(saved);
    } catch (error) {
      setFormError(errText(error, '保存复盘失败，请重试。'));
      setSaving(false);
    }
  };

  return (
    <Modal
      isOpen
      onClose={() => { if (!saving) onClose(); }}
      title={`${existing ? '编辑复盘' : '写复盘'} · ${schedule.company} · ${schedule.roundLabel}`}
      maxWidth="max-w-3xl"
    >
      <form className="is-form" onSubmit={handleSubmit}>
        <div className="is-review-context">
          <span><Building2 size={13} /> {schedule.company}</span>
          <span><Briefcase size={13} /> {schedule.role}</span>
          <span><Clock3 size={13} /> {formatDateTime(schedule.scheduledAt)}</span>
        </div>

        <div className="is-field">
          <span>面试结果</span>
          <div className="is-result-grid" role="radiogroup" aria-label="面试结果">
            {REVIEW_RESULT_OPTIONS.map((option) => (
              <button
                key={option.value}
                type="button"
                role="radio"
                aria-checked={result === option.value}
                className={`is-result-btn ${resultTone(option.value)} ${result === option.value ? 'is-active' : ''}`}
                onClick={() => setResult(option.value)}
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>

        <div className="is-rating-grid">
          <RatingInput label="综合表现" value={overallRating} onChange={setOverallRating} />
          <RatingInput label="面试难度" value={difficultyRating} onChange={setDifficultyRating} />
        </div>

        <label className="is-field is-field-full">
          <span>被问到的问题</span>
          <textarea
            value={questionsAsked}
            onChange={(event) => setQuestionsAsked(event.target.value)}
            rows={4}
            maxLength={8000}
            placeholder="把印象深的题逐条记下来，方便补进题库和复盘…"
          />
        </label>

        <div className="is-form-grid">
          <label className="is-field">
            <span>答得好的地方</span>
            <textarea
              value={wentWell}
              onChange={(event) => setWentWell(event.target.value)}
              rows={3}
              maxLength={4000}
              placeholder="哪些回答有数据、有结构、对方有追问兴趣？"
            />
          </label>
          <label className="is-field">
            <span>答得不好的地方</span>
            <textarea
              value={wentPoorly}
              onChange={(event) => setWentPoorly(event.target.value)}
              rows={3}
              maxLength={4000}
              placeholder="哪道题卡壳、哪个指标没讲清、哪个追问没接住？"
            />
          </label>
        </div>

        <label className="is-field is-field-full">
          <span>面试官反馈 / 信号</span>
          <textarea
            value={interviewerFeedback}
            onChange={(event) => setInterviewerFeedback(event.target.value)}
            rows={3}
            maxLength={4000}
            placeholder="对方的关注点、表情/追问信号、透露出的下一轮信息…"
          />
        </label>

        <label className="is-field is-field-full">
          <span>下一步行动</span>
          <textarea
            value={nextActions}
            onChange={(event) => setNextActions(event.target.value)}
            rows={3}
            maxLength={4000}
            placeholder="例如：补一版成本模型、准备二面项目深挖、48 小时后跟进 HR…"
          />
        </label>

        <label className="is-field is-field-full is-follow-field">
          <span>跟进日期 <em className="is-optional">（可选）</em></span>
          <div className="is-follow-row">
            <input
              type="datetime-local"
              value={followUpAt}
              onChange={(event) => setFollowUpAt(event.target.value)}
            />
            {followUpAt && (
              <button type="button" className="is-btn is-btn-ghost is-btn-sm" onClick={() => setFollowUpAt('')}>
                清空
              </button>
            )}
          </div>
        </label>

        <div className="is-assistant-card">
          <Sparkles size={14} />
          <div>
            <strong>复盘助手</strong>
            <p>{reviewAssistantTip(result)}</p>
          </div>
        </div>

        {formError && (
          <div className="is-alert is-alert-error" role="alert">
            <AlertTriangle size={15} />
            <span>{formError}</span>
          </div>
        )}

        <div className="is-form-actions">
          <button type="button" className="is-btn is-btn-ghost" onClick={onClose} disabled={saving}>
            取消
          </button>
          <button type="submit" className="is-btn is-btn-primary" disabled={saving}>
            {saving ? <RefreshCw size={14} className="is-spin" /> : <CheckCircle2 size={14} />}
            {saving ? '保存中…' : '保存复盘'}
          </button>
        </div>
      </form>
    </Modal>
  );
};

/* ── 单条安排卡片 ──────────────────────────────────────────── */

interface ScheduleCardProps {
  schedule: InterviewSchedule;
  busy: boolean;
  onEdit: (schedule: InterviewSchedule) => void;
  onReview: (schedule: InterviewSchedule) => void;
  onNextRound: (schedule: InterviewSchedule) => void;
  onCancel: (schedule: InterviewSchedule) => void;
  onRestore: (schedule: InterviewSchedule) => void;
  onDelete: (schedule: InterviewSchedule) => void;
  onSync: (schedule: InterviewSchedule) => void;
  onOpenCalendar: () => void;
}

const ScheduleCard: React.FC<ScheduleCardProps> = ({
  schedule,
  busy,
  onEdit,
  onReview,
  onNextRound,
  onCancel,
  onRestore,
  onDelete,
  onSync,
  onOpenCalendar,
}) => {
  const review = schedule.review;
  const prepHints = schedule.status === 'scheduled' ? buildPrepHints(schedule) : [];
  const followTip = buildFollowUpTip(schedule);
  const canNextRound = Boolean(review && (review.result === 'passed' || review.result === 'pending'));
  const LocationIcon = schedule.meetingMode === 'video' ? Video : schedule.meetingMode === 'phone' ? Phone : MapPin;

  return (
    <article className={`is-card ${schedule.status === 'cancelled' ? 'is-cancelled' : ''} ${schedule.needsReview ? 'is-due' : ''}`}>
      <header className="is-card-head">
        <div className="is-card-title">
          <div className="is-card-company">
            <Building2 size={16} />
            <h3>{schedule.company}</h3>
            <span className={`is-status-pill is-status-${schedule.status}`}>{schedule.statusLabel}</span>
            {schedule.status === 'scheduled' && (
              <span className="is-day-pill">{schedule.isPast ? '已到时间' : relativeDayLabel(schedule.scheduledAt)}</span>
            )}
            {schedule.needsReview && <span className="is-due-pill">待写复盘</span>}
          </div>
          <div className="is-card-role">
            <Briefcase size={13} />
            <span>{schedule.role}</span>
            {schedule.salary && <span className="is-salary">{schedule.salary}</span>}
          </div>
        </div>
        <div className="is-card-badges">
          <span className="is-round-badge">{schedule.roundLabel}</span>
          {schedule.roundNote && <span className="is-soft-badge">{schedule.roundNote}</span>}
          {schedule.hasSeniorLeader && <span className="is-flag-badge is-senior">高层领导</span>}
          {schedule.hasBoss && <span className="is-flag-badge is-boss">老板</span>}
        </div>
      </header>

      <div className="is-card-meta">
        <span><CalendarClock size={13} /> {formatDateTime(schedule.scheduledAt)} – {formatTimeOnly(schedule.endsAt)}</span>
        <span><Clock3 size={13} /> {schedule.durationMinutes} 分钟</span>
        <span><LocationIcon size={13} /> {schedule.meetingModeLabel}{schedule.location ? ` · ${schedule.location}` : ''}</span>
        {schedule.interviewerNames && <span><UserRound size={13} /> {schedule.interviewerNames}</span>}
        <span className={schedule.calendarLinked ? 'is-cal-ok' : 'is-cal-off'}>
          <CalendarDays size={13} />
          {schedule.calendarLinked ? '已同步周历' : schedule.status === 'cancelled' ? '已从周历移除' : '周历未同步'}
        </span>
      </div>

      {schedule.notes && <p className="is-card-notes">{schedule.notes}</p>}

      {schedule.jdText && (
        <details className="is-jd-details">
          <summary>查看 JD 快照（{schedule.jdText.length} 字符）</summary>
          <pre>{schedule.jdText}</pre>
        </details>
      )}

      {prepHints.length > 0 && (
        <div className="is-prep-box">
          <div className="is-prep-title"><Sparkles size={13} /> 面试前准备清单（复盘助手）</div>
          <ul>
            {prepHints.map((hint) => <li key={hint}>{hint}</li>)}
          </ul>
        </div>
      )}

      {review && (
        <section className={`is-review-box ${resultTone(review.result)}`} aria-label="面试复盘">
          <div className="is-review-head">
            <div className="is-review-title">
              <span className={`is-result-pill ${resultTone(review.result)}`}>{review.resultLabel}</span>
              <strong>复盘记录</strong>
            </div>
            <div className="is-review-ratings">
              {review.overallRating != null && (
                <span><Star size={12} /> 综合 {review.overallRating}/5</span>
              )}
              {review.difficultyRating != null && (
                <span>难度 {review.difficultyRating}/5</span>
              )}
              {review.followUpAt && (
                <span><CalendarClock size={12} /> 跟进 {formatDateTime(review.followUpAt)}</span>
              )}
            </div>
          </div>
          <div className="is-review-body">
            {review.questionsAsked && (
              <div><h4>被问到的问题</h4><p>{review.questionsAsked}</p></div>
            )}
            {review.wentWell && (
              <div><h4>答得好</h4><p>{review.wentWell}</p></div>
            )}
            {review.wentPoorly && (
              <div><h4>待补强</h4><p>{review.wentPoorly}</p></div>
            )}
            {review.interviewerFeedback && (
              <div><h4>面试官反馈 / 信号</h4><p>{review.interviewerFeedback}</p></div>
            )}
            {review.nextActions && (
              <div className="is-next-actions"><h4>下一步行动</h4><p>{review.nextActions}</p></div>
            )}
          </div>
          {followTip && (
            <div className="is-follow-tip">
              <Sparkles size={13} />
              <span>{followTip}</span>
            </div>
          )}
        </section>
      )}

      <footer className="is-card-actions">
        <div className="is-card-actions-main">
          {schedule.status !== 'cancelled' && (
            <button
              type="button"
              className={`is-btn ${schedule.needsReview ? 'is-btn-primary' : (review ? 'is-btn-soft' : 'is-btn-soft')}`}
              onClick={() => onReview(schedule)}
              disabled={busy}
            >
              {review ? <Pencil size={13} /> : <Star size={13} />}
              {review ? '编辑复盘' : schedule.needsReview ? '补写复盘' : '写复盘'}
            </button>
          )}
          {canNextRound && (
            <button
              type="button"
              className="is-btn is-btn-soft"
              onClick={() => onNextRound(schedule)}
              disabled={busy}
            >
              <ArrowRight size={13} />
              {review?.result === 'passed' ? '安排下一轮' : '跟进下一轮'}
            </button>
          )}
          {schedule.calendarLinked ? (
            <button type="button" className="is-btn is-btn-ghost" onClick={onOpenCalendar}>
              <CalendarDays size={13} /> 查看周历
            </button>
          ) : schedule.status !== 'cancelled' ? (
            <button type="button" className="is-btn is-btn-ghost" onClick={() => onSync(schedule)} disabled={busy}>
              {busy ? <RefreshCw size={13} className="is-spin" /> : <CalendarDays size={13} />} 同步周历
            </button>
          ) : null}
        </div>
        <div className="is-card-actions-side">
          <button type="button" className="is-btn is-btn-ghost is-btn-sm" onClick={() => onEdit(schedule)} disabled={busy}>
            <Pencil size={12} /> 编辑
          </button>
          {schedule.status === 'scheduled' && (
            <button type="button" className="is-btn is-btn-ghost is-btn-sm" onClick={() => onCancel(schedule)} disabled={busy}>
              <XCircle size={12} /> 取消
            </button>
          )}
          {schedule.status === 'cancelled' && (
            <button type="button" className="is-btn is-btn-ghost is-btn-sm" onClick={() => onRestore(schedule)} disabled={busy}>
              <RotateCcw size={12} /> 恢复
            </button>
          )}
          <button
            type="button"
            className="is-btn is-btn-ghost is-btn-sm is-btn-danger"
            onClick={() => onDelete(schedule)}
            disabled={busy}
          >
            <Trash2 size={12} /> 删除
          </button>
        </div>
      </footer>
    </article>
  );
};

/* ── 主标签页 ──────────────────────────────────────────────── */

export const InterviewScheduleTab: React.FC = () => {
  const [items, setItems] = useState<InterviewSchedule[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState('');
  const [notice, setNotice] = useState('');
  const [filter, setFilter] = useState<FilterKey>('all');
  const [search, setSearch] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [formState, setFormState] = useState<FormState | null>(null);
  const [formNonce, setFormNonce] = useState(0);
  const [reviewTarget, setReviewTarget] = useState<InterviewSchedule | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<InterviewSchedule | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setListError('');
    try {
      const next = await fetchInterviewSchedules();
      setItems(next);
    } catch (error) {
      setListError(errText(error, '读取面试安排失败，请稍后重试。'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const applySaved = useCallback((saved: InterviewSchedule) => {
    setItems((prev) => {
      const exists = prev.some((item) => item.id === saved.id);
      if (exists) return prev.map((item) => (item.id === saved.id ? saved : item));
      return [saved, ...prev];
    });
  }, []);

  const stats = useMemo(() => {
    const upcoming = items.filter((item) => item.status === 'scheduled' && !item.needsReview).length;
    const needsReview = items.filter((item) => item.needsReview).length;
    const reviewed = items.filter((item) => item.review !== null).length;
    const passed = items.filter((item) => item.review?.result === 'passed').length;
    const decided = items.filter(
      (item) => item.review?.result === 'passed' || item.review?.result === 'rejected',
    ).length;
    return {
      upcoming,
      needsReview,
      reviewed,
      passed,
      decided,
      passRate: decided > 0 ? Math.round((passed / decided) * 100) : null,
      cancelled: items.filter((item) => item.status === 'cancelled').length,
    };
  }, [items]);

  const filterOptions: Array<{ key: FilterKey; label: string; count: number }> = [
    { key: 'all', label: '全部', count: items.length },
    { key: 'upcoming', label: '待面试', count: stats.upcoming },
    { key: 'needs_review', label: '待写复盘', count: stats.needsReview },
    { key: 'reviewed', label: '已复盘', count: stats.reviewed },
    { key: 'cancelled', label: '已取消', count: stats.cancelled },
  ];

  const visibleItems = useMemo(() => {
    const query = search.trim().toLowerCase();
    let list = items;
    if (filter === 'upcoming') list = list.filter((item) => item.status === 'scheduled' && !item.needsReview);
    else if (filter === 'needs_review') list = list.filter((item) => item.needsReview);
    else if (filter === 'reviewed') list = list.filter((item) => item.review !== null);
    else if (filter === 'cancelled') list = list.filter((item) => item.status === 'cancelled');
    if (query) {
      list = list.filter((item) => [
        item.company,
        item.role,
        item.salary,
        item.roundLabel,
        item.roundNote,
        item.interviewerNames,
        item.location,
      ].some((field) => field.toLowerCase().includes(query)));
    }
    return sortSchedules(list);
  }, [items, filter, search]);

  const openCreate = () => {
    setFormNonce((value) => value + 1);
    setFormState({});
  };

  const openEdit = (schedule: InterviewSchedule) => {
    setFormNonce((value) => value + 1);
    setFormState({ initial: schedule });
  };

  const openNextRound = (schedule: InterviewSchedule) => {
    setFormNonce((value) => value + 1);
    setFormState({
      seed: {
        company: schedule.company,
        role: schedule.role,
        salary: schedule.salary,
        jdText: schedule.jdText,
        jdJobId: schedule.jdJobId,
        roundType: nextRoundType(schedule.roundType),
        hasSeniorLeader: schedule.hasSeniorLeader,
        hasBoss: schedule.hasBoss,
        meetingMode: schedule.meetingMode,
        durationMinutes: schedule.durationMinutes,
      },
    });
  };

  const handleFormSaved = (saved: InterviewSchedule, isEdit: boolean) => {
    applySaved(saved);
    setFormState(null);
    const syncNote = saved.calendarLinked
      ? '已同步到周历。'
      : saved.status === 'cancelled'
        ? '当前已取消，不占用周历。'
        : '周历同步未完成，可在卡片上点「同步周历」。';
    setNotice(`${isEdit ? '面试安排已更新' : '面试安排已创建'}，${syncNote}`);
  };

  const handleReviewSaved = (saved: InterviewSchedule) => {
    applySaved(saved);
    setReviewTarget(null);
    setNotice(saved.review?.result === 'passed'
      ? '复盘已保存，安排已标记为完成；可在卡片上直接「安排下一轮」。'
      : '复盘已保存，安排已标记为完成。');
  };

  const handleSetStatus = async (schedule: InterviewSchedule, nextStatus: 'scheduled' | 'cancelled') => {
    setBusyId(schedule.id);
    setListError('');
    setNotice('');
    try {
      const saved = await updateInterviewSchedule(schedule.id, { status: nextStatus });
      applySaved(saved);
      await refreshCalendarStore();
      setNotice(nextStatus === 'cancelled' ? '已取消安排，并从周历移除对应时间块。' : '已恢复安排，并重新同步到周历。');
    } catch (error) {
      setListError(errText(error, '更新面试安排状态失败，请重试。'));
    } finally {
      setBusyId(null);
    }
  };

  const handleSyncCalendar = async (schedule: InterviewSchedule) => {
    setBusyId(schedule.id);
    setListError('');
    setNotice('');
    try {
      const saved = await syncInterviewScheduleCalendar(schedule.id);
      applySaved(saved);
      await refreshCalendarStore();
      setNotice('已重新同步到周历。');
    } catch (error) {
      setListError(errText(error, '同步周历失败，请重试。'));
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (target: InterviewSchedule) => {
    setBusyId(target.id);
    setListError('');
    setNotice('');
    try {
      await deleteInterviewSchedule(target.id);
      setItems((prev) => prev.filter((item) => item.id !== target.id));
      await refreshCalendarStore();
      setNotice('已删除面试安排；对应周历时间块和复盘记录已清理。');
    } catch (error) {
      setListError(errText(error, '删除面试安排失败，请重试。'));
    } finally {
      setBusyId(null);
    }
  };

  const openCalendar = () => {
    useUIStore.getState().setActiveView('calendar2');
  };

  return (
    <div className="is-page">
      <section className="is-hero">
        <div className="is-hero-copy">
          <span className="is-eyebrow">INTERVIEW PIPELINE · 安排 + 复盘助手</span>
          <h2>把每场面试排进周历，把每次反馈沉淀成下一轮准备。</h2>
          <p>
            每条安排关联 JD、轮次与出席领导，保存后自动生成周历时间块；
            面完写下结构化复盘，通过或等通知时可一键预填下一轮。
          </p>
        </div>
        <div className="is-hero-actions">
          <button type="button" className="is-btn is-btn-ghost" onClick={openCalendar}>
            <CalendarDays size={14} /> 打开周历
          </button>
          <button type="button" className="is-btn is-btn-primary" onClick={openCreate}>
            <Plus size={14} /> 新建面试安排
          </button>
        </div>
      </section>

      <section className="is-stats" aria-label="面试安排统计">
        <div className="is-stat">
          <span className="is-stat-icon"><CalendarClock size={16} /></span>
          <div><strong>{stats.upcoming}</strong><span>待面试</span></div>
        </div>
        <div className={`is-stat ${stats.needsReview > 0 ? 'is-attention' : ''}`}>
          <span className="is-stat-icon"><Star size={16} /></span>
          <div><strong>{stats.needsReview}</strong><span>待写复盘</span></div>
        </div>
        <div className="is-stat">
          <span className="is-stat-icon is-ok"><CheckCircle2 size={16} /></span>
          <div><strong>{stats.reviewed}</strong><span>已复盘</span></div>
        </div>
        <div className="is-stat">
          <span className="is-stat-icon"><Sparkles size={16} /></span>
          <div>
            <strong>{stats.passRate == null ? '—' : `${stats.passRate}%`}</strong>
            <span>通过率{stats.decided > 0 ? `（${stats.passed}/${stats.decided}）` : ''}</span>
          </div>
        </div>
      </section>

      {listError && (
        <div className="is-alert is-alert-error" role="alert">
          <AlertTriangle size={15} />
          <span>{listError}</span>
          <button type="button" className="is-inline-btn" onClick={() => { void load(); }}>重试</button>
        </div>
      )}
      {notice && (
        <div className="is-alert is-alert-ok" role="status">
          <CheckCircle2 size={15} />
          <span>{notice}</span>
          <button type="button" className="is-inline-btn" onClick={() => setNotice('')}>关闭</button>
        </div>
      )}

      <div className="is-toolbar">
        <div className="is-filters" role="tablist" aria-label="按状态筛选面试安排">
          {filterOptions.map((option) => (
            <button
              key={option.key}
              type="button"
              role="tab"
              aria-selected={filter === option.key}
              className={`is-filter ${filter === option.key ? 'is-active' : ''}`}
              onClick={() => setFilter(option.key)}
            >
              {option.label}
              <span>{option.count}</span>
            </button>
          ))}
        </div>
        <label className="is-search">
          <Search size={14} />
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="搜索公司 / 岗位 / 轮次 / 面试官"
            aria-label="搜索面试安排"
          />
        </label>
      </div>

      {loading && items.length === 0 ? (
        <div className="is-empty">
          <RefreshCw size={24} className="is-spin" />
          <p>正在读取面试安排…</p>
        </div>
      ) : visibleItems.length === 0 ? (
        <div className="is-empty">
          <CalendarClock size={28} />
          <h3>{items.length === 0 ? '还没有面试安排' : '没有匹配的面试安排'}</h3>
          <p>
            {items.length === 0
              ? '先排一场面试：关联 JD、选轮次与是否高层/老板出席，保存后自动进周历。'
              : '换一个筛选条件或清空搜索关键词试试。'}
          </p>
          {items.length === 0 ? (
            <button type="button" className="is-btn is-btn-primary" onClick={openCreate}>
              <Plus size={14} /> 新建第一条面试安排
            </button>
          ) : (
            <button
              type="button"
              className="is-btn is-btn-soft"
              onClick={() => { setFilter('all'); setSearch(''); }}
            >
              清空筛选
            </button>
          )}
        </div>
      ) : (
        <div className="is-list">
          {visibleItems.map((schedule) => (
            <ScheduleCard
              key={schedule.id}
              schedule={schedule}
              busy={busyId === schedule.id}
              onEdit={openEdit}
              onReview={setReviewTarget}
              onNextRound={openNextRound}
              onCancel={(item) => { void handleSetStatus(item, 'cancelled'); }}
              onRestore={(item) => { void handleSetStatus(item, 'scheduled'); }}
              onDelete={setDeleteTarget}
              onSync={(item) => { void handleSyncCalendar(item); }}
              onOpenCalendar={openCalendar}
            />
          ))}
        </div>
      )}

      {formState && (
        <ScheduleFormModal
          key={`schedule-form-${formNonce}`}
          initial={formState.initial}
          seed={formState.seed}
          onClose={() => setFormState(null)}
          onSaved={handleFormSaved}
        />
      )}

      {reviewTarget && (
        <ReviewModal
          key={`review-${reviewTarget.id}-${reviewTarget.review?.updatedAt ?? 'new'}`}
          schedule={reviewTarget}
          onClose={() => setReviewTarget(null)}
          onSaved={handleReviewSaved}
        />
      )}

      <ConfirmDialog
        isOpen={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (deleteTarget) void handleDelete(deleteTarget);
        }}
        title="删除面试安排"
        message={`确认删除「${deleteTarget?.company ?? ''} · ${deleteTarget?.role ?? ''}」吗？对应周历时间块和复盘记录会一并清理。`}
        confirmText="删除"
        variant="danger"
      />
    </div>
  );
};