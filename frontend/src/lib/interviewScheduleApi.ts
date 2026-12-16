import { apiFetch } from './videoApi';

export type InterviewRoundType = 'first' | 'second' | 'third' | 'hr' | 'final' | 'other';
export type InterviewMeetingMode = 'video' | 'onsite' | 'phone';
export type InterviewScheduleStatus = 'scheduled' | 'completed' | 'cancelled';
export type InterviewReviewResult = 'passed' | 'rejected' | 'pending' | 'withdrawn';

export interface InterviewReview {
  id: string;
  scheduleId: string;
  result: InterviewReviewResult;
  resultLabel: string;
  overallRating: number | null;
  difficultyRating: number | null;
  questionsAsked: string;
  wentWell: string;
  wentPoorly: string;
  interviewerFeedback: string;
  nextActions: string;
  followUpAt: string | null;
  createdAt: string | null;
  updatedAt: string | null;
}

export interface InterviewSchedule {
  id: string;
  company: string;
  role: string;
  salary: string;
  jdText: string;
  jdJobId: string | null;
  roundType: InterviewRoundType;
  roundLabel: string;
  roundNote: string;
  hasSeniorLeader: boolean;
  hasBoss: boolean;
  interviewerNames: string;
  meetingMode: InterviewMeetingMode;
  meetingModeLabel: string;
  location: string;
  scheduledAt: string;
  durationMinutes: number;
  endsAt: string;
  status: InterviewScheduleStatus;
  statusLabel: string;
  calendarItemId: string | null;
  calendarLinked: boolean;
  notes: string;
  isPast: boolean;
  needsReview: boolean;
  review: InterviewReview | null;
  createdAt: string | null;
  updatedAt: string | null;
}

export interface InterviewScheduleInput {
  company: string;
  role: string;
  salary?: string;
  jdText?: string;
  jdJobId?: string | null;
  roundType: InterviewRoundType;
  roundNote?: string;
  hasSeniorLeader: boolean;
  hasBoss: boolean;
  interviewerNames?: string;
  meetingMode: InterviewMeetingMode;
  location?: string;
  scheduledAt: string;
  durationMinutes: number;
  notes?: string;
}

export type InterviewScheduleUpdateInput = Partial<InterviewScheduleInput> & {
  status?: InterviewScheduleStatus;
};

export interface InterviewReviewInput {
  result: InterviewReviewResult;
  overallRating?: number | null;
  difficultyRating?: number | null;
  questionsAsked?: string;
  wentWell?: string;
  wentPoorly?: string;
  interviewerFeedback?: string;
  nextActions?: string;
  followUpAt?: string | null;
}

function toApiPayload(input: InterviewScheduleUpdateInput): Record<string, unknown> {
  const payload: Record<string, unknown> = {};
  const assign = (apiKey: string, value: unknown) => {
    if (value !== undefined) payload[apiKey] = value;
  };
  assign('company', input.company);
  assign('role', input.role);
  assign('salary', input.salary);
  assign('jd_text', input.jdText);
  assign('jd_job_id', input.jdJobId);
  assign('round_type', input.roundType);
  assign('round_note', input.roundNote);
  assign('has_senior_leader', input.hasSeniorLeader);
  assign('has_boss', input.hasBoss);
  assign('interviewer_names', input.interviewerNames);
  assign('meeting_mode', input.meetingMode);
  assign('location', input.location);
  assign('scheduled_at', input.scheduledAt);
  assign('duration_minutes', input.durationMinutes);
  assign('notes', input.notes);
  assign('status', input.status);
  return payload;
}

/** 列表每次都回源：写操作后服务端已 bump 缓存版本，前端也要拿到最新日历同步状态。 */
export async function fetchInterviewSchedules(): Promise<InterviewSchedule[]> {
  const data = await apiFetch<{ items: InterviewSchedule[] }>('/api/interview/schedules', {
    cacheTtlMs: 0,
    timeoutMs: 30000,
  });
  return data.items;
}

export async function createInterviewSchedule(input: InterviewScheduleInput): Promise<InterviewSchedule> {
  return apiFetch<InterviewSchedule>('/api/interview/schedules', {
    method: 'POST',
    body: JSON.stringify(toApiPayload(input)),
    timeoutMs: 30000,
  });
}

export async function updateInterviewSchedule(
  scheduleId: string,
  input: InterviewScheduleUpdateInput,
): Promise<InterviewSchedule> {
  return apiFetch<InterviewSchedule>(`/api/interview/schedules/${encodeURIComponent(scheduleId)}`, {
    method: 'PATCH',
    body: JSON.stringify(toApiPayload(input)),
    timeoutMs: 30000,
  });
}

export async function deleteInterviewSchedule(scheduleId: string): Promise<void> {
  await apiFetch<{ ok: boolean }>(`/api/interview/schedules/${encodeURIComponent(scheduleId)}`, {
    method: 'DELETE',
    timeoutMs: 30000,
  });
}

export async function saveInterviewReview(
  scheduleId: string,
  input: InterviewReviewInput,
): Promise<InterviewSchedule> {
  return apiFetch<InterviewSchedule>(`/api/interview/schedules/${encodeURIComponent(scheduleId)}/review`, {
    method: 'PUT',
    body: JSON.stringify({
      result: input.result,
      overall_rating: input.overallRating ?? null,
      difficulty_rating: input.difficultyRating ?? null,
      questions_asked: input.questionsAsked ?? '',
      went_well: input.wentWell ?? '',
      went_poorly: input.wentPoorly ?? '',
      interviewer_feedback: input.interviewerFeedback ?? '',
      next_actions: input.nextActions ?? '',
      follow_up_at: input.followUpAt ?? null,
    }),
    timeoutMs: 30000,
  });
}

export async function syncInterviewScheduleCalendar(scheduleId: string): Promise<InterviewSchedule> {
  return apiFetch<InterviewSchedule>(
    `/api/interview/schedules/${encodeURIComponent(scheduleId)}/sync-calendar`,
    { method: 'POST', timeoutMs: 30000 },
  );
}

export const ROUND_OPTIONS: Array<{ value: InterviewRoundType; label: string }> = [
  { value: 'first', label: '一面' },
  { value: 'second', label: '二面' },
  { value: 'third', label: '三面' },
  { value: 'hr', label: 'HR 面' },
  { value: 'final', label: '终面' },
  { value: 'other', label: '其他' },
];

export const MEETING_MODE_OPTIONS: Array<{ value: InterviewMeetingMode; label: string }> = [
  { value: 'video', label: '视频面试' },
  { value: 'onsite', label: '现场面试' },
  { value: 'phone', label: '电话面试' },
];

export const REVIEW_RESULT_OPTIONS: Array<{ value: InterviewReviewResult; label: string }> = [
  { value: 'passed', label: '通过' },
  { value: 'pending', label: '等通知' },
  { value: 'rejected', label: '未通过' },
  { value: 'withdrawn', label: '未参加' },
];

export function nextRoundType(round: InterviewRoundType): InterviewRoundType {
  if (round === 'first') return 'second';
  if (round === 'second') return 'third';
  if (round === 'third' || round === 'hr') return 'final';
  return 'other';
}

export function nextRoundLabel(round: InterviewRoundType): string {
  return ROUND_OPTIONS.find((item) => item.value === nextRoundType(round))?.label ?? '下一轮';
}