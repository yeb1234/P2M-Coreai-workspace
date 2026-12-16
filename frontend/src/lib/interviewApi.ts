import { apiFetch } from './videoApi';
import type {
  BookData,
  BookIndexItem,
  InterviewAttempt,
  InterviewEvaluation,
  InterviewLibraryMeta,
  InterviewQuestion,
  InterviewQuestionPage,
  InterviewQuestionReport,
  InterviewSearchPayload,
  InterviewState,
  InterviewStats,
  GeneratedInterviewJD,
  InterviewPlan,
  InterviewPlanStyle,
  KbBaseline,
  KbCompareResult,
  KnowledgeArticle,
  KnowledgeSummary,
  ParsedResumeUpload,
} from '../data/interview/types';

/** 上传简历文件（MD / TXT / DOCX / PDF），后端解析成可编辑文本。 */
export async function parseResumeFile(file: File): Promise<ParsedResumeUpload> {
  const form = new FormData();
  form.append('file', file, file.name);
  return apiFetch<ParsedResumeUpload>('/api/interview/resume/parse', {
    method: 'POST',
    body: form,
    timeoutMs: 60000,
  });
}

/** 生成 JD：后端先走百炼 WebSearch MCP，再交给当前 LLM。 */
export async function generateInterviewJD(input: {
  company: string;
  role: string;
  salary: string;
  extra?: string;
}): Promise<GeneratedInterviewJD> {
  return apiFetch<GeneratedInterviewJD>('/api/interview/plan/jd', {
    method: 'POST',
    body: JSON.stringify({
      company: input.company,
      role: input.role,
      salary: input.salary,
      extra: input.extra ?? '',
    }),
    // 测试阶段本地模型放宽等待：后端 JD 生成可到 600s，前端多留余量
    timeoutMs: 720000,
  });
}

/** 生成模拟面试计划：第一阶段固定调用联网搜索 MCP。 */
export async function generateInterviewPlan(input: {
  company: string;
  role: string;
  salary: string;
  jd: string;
  resume: string;
  durationMinutes: number;
  styles: InterviewPlanStyle[];
}): Promise<InterviewPlan> {
  return apiFetch<InterviewPlan>('/api/interview/plan/generate', {
    method: 'POST',
    body: JSON.stringify({
      company: input.company,
      role: input.role,
      salary: input.salary,
      jd: input.jd,
      resume: input.resume,
      duration_minutes: input.durationMinutes,
      styles: input.styles,
    }),
    // 120 分钟计划约 20 题，本地模型可能要生成 10 分钟以上；后端 900s + 联网检索
    timeoutMs: 1200000,
  });
}

export async function evaluateInterviewAnswer(input: {
  questionId: string;
  question: string;
  reference: string;
  answer: string;
  qtype: string;
  difficulty: string;
  title: string;
  groupKey: string;
  projectContext?: string;
}): Promise<InterviewEvaluation> {
  return apiFetch<InterviewEvaluation>('/api/interview/evaluate', {
    method: 'POST',
    body: JSON.stringify({
      question_id: input.questionId,
      question: input.question,
      reference: input.reference,
      answer: input.answer,
      qtype: input.qtype,
      difficulty: input.difficulty,
      title: input.title,
      group_key: input.groupKey,
      project_context: input.projectContext ?? '',
    }),
    // 后端本地评估超时 300s，前端留余量
    timeoutMs: 360000,
  });
}

export async function fetchP5Baseline(): Promise<KbBaseline> {
  return apiFetch<KbBaseline>('/api/interview/kb-baseline');
}

export async function compareKnowledgeBase(profile: string): Promise<KbCompareResult> {
  return apiFetch<KbCompareResult>('/api/interview/kb-compare', {
    method: 'POST',
    body: JSON.stringify({ profile }),
    // 后端本地对标超时 300s
    timeoutMs: 360000,
  });
}

export async function fetchInterviewProgress(): Promise<InterviewState[]> {
  const result = await apiFetch<{ items: InterviewState[] }>('/api/interview/progress');
  return result.items;
}

export async function updateInterviewProgress(input: {
  questionId: string;
  starred?: boolean;
  mastered?: boolean;
  confidence?: number;
}): Promise<InterviewState> {
  return apiFetch<InterviewState>('/api/interview/progress', {
    method: 'POST',
    body: JSON.stringify({
      question_id: input.questionId,
      starred: input.starred,
      mastered: input.mastered,
      confidence: input.confidence,
    }),
  });
}

export async function fetchInterviewStats(): Promise<InterviewStats> {
  return apiFetch<InterviewStats>('/api/interview/stats');
}

export async function fetchInterviewLibraryMeta(): Promise<InterviewLibraryMeta> {
  return apiFetch<InterviewLibraryMeta>('/api/interview/library');
}

export async function fetchInterviewQuestionSummaries(input?: {
  q?: string;
  group?: string;
  qtype?: string;
  source?: string;
  track?: string;
  project?: string;
  offset?: number;
  limit?: number;
}): Promise<InterviewQuestionPage> {
  const params = new URLSearchParams();
  if (input?.q) params.set('q', input.q);
  if (input?.group) params.set('group', input.group);
  if (input?.qtype) params.set('qtype', input.qtype);
  if (input?.source) params.set('source', input.source);
  if (input?.track) params.set('track', input.track);
  if (input?.project) params.set('project', input.project);
  params.set('offset', String(input?.offset ?? 0));
  params.set('limit', String(input?.limit ?? 400));
  return apiFetch<InterviewQuestionPage>(`/api/interview/questions?${params.toString()}`);
}

export async function fetchInterviewQuestionDetail(questionId: string): Promise<InterviewQuestion> {
  return apiFetch<InterviewQuestion>(`/api/interview/questions/${encodeURIComponent(questionId)}`);
}

export async function fetchRandomInterviewQuestion(input?: {
  track?: string;
  project?: string;
}): Promise<InterviewQuestion> {
  const params = new URLSearchParams();
  if (input?.track) params.set('track', input.track);
  if (input?.project) params.set('project', input.project);
  const suffix = params.toString() ? `?${params.toString()}` : '';
  return apiFetch<InterviewQuestion>(`/api/interview/questions/random${suffix}`);
}

export async function fetchInterviewQuestionReport(questionId: string): Promise<{
  reported: boolean;
  latest: InterviewQuestionReport | null;
}> {
  return apiFetch(`/api/interview/question-reports/${encodeURIComponent(questionId)}`);
}

export async function reportInterviewQuestion(input: {
  questionId: string;
  reason: InterviewQuestionReport['reason'];
  detail?: string;
}): Promise<{ ok: boolean; report: InterviewQuestionReport }> {
  return apiFetch('/api/interview/question-reports', {
    method: 'POST',
    body: JSON.stringify({
      question_id: input.questionId,
      reason: input.reason,
      detail: input.detail ?? '',
    }),
  });
}

export async function fetchInterviewKnowledgeSummaries(): Promise<{
  version: string;
  count: number;
  items: KnowledgeSummary[];
}> {
  return apiFetch('/api/interview/knowledge');
}

export async function fetchInterviewKnowledgeDetail(articleId: string): Promise<KnowledgeArticle> {
  return apiFetch<KnowledgeArticle>(`/api/interview/knowledge/${encodeURIComponent(articleId)}`);
}

export async function searchInterviewLibrary(query: string, limit = 8): Promise<InterviewSearchPayload> {
  const params = new URLSearchParams({ q: query, limit: String(limit) });
  return apiFetch<InterviewSearchPayload>(`/api/interview/search?${params.toString()}`);
}

export async function fetchInterviewAttempts(limit = 20): Promise<InterviewAttempt[]> {
  const result = await apiFetch<{ items: InterviewAttempt[] }>(`/api/interview/attempts?limit=${limit}`);
  return result.items;
}

export async function fetchBookIndex(): Promise<BookIndexItem[]> {
  const response = await fetch('/interview-books/index.json', { credentials: 'same-origin' });
  if (!response.ok) throw new Error(`书库索引加载失败（HTTP ${response.status}）`);
  const payload = (await response.json()) as { books?: BookIndexItem[] };
  return payload.books ?? [];
}

export async function fetchBook(bookId: string): Promise<BookData> {
  const response = await fetch(`/interview-books/${encodeURIComponent(bookId)}.json`, {
    credentials: 'same-origin',
  });
  if (!response.ok) throw new Error(`《${bookId}》加载失败（HTTP ${response.status}）`);
  return (await response.json()) as BookData;
}
