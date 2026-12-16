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

export type InterviewPlanJobKind = 'plan' | 'jd';
export type InterviewPlanJobStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled';
/** 生成通道：auto 沿用系统双通道策略；local / external 为快捷按钮显式指定，不做跨通道兜底。 */
export type InterviewPlanLLMProvider = 'auto' | 'local' | 'external';

/** 提交任务时保存的参数快照，历史记录复用参数时回填表单。 */
export interface InterviewPlanJobPayload {
  company?: string;
  role?: string;
  salary?: string;
  jd?: string;
  resume?: string;
  duration_minutes?: number;
  styles?: InterviewPlanStyle[];
  extra?: string;
  llm_provider?: InterviewPlanLLMProvider;
  llm_model?: string;
  plan_mode?: 'standard' | 'full';
  full_category?: string;
}

/** 面试计划 / JD 生成后台任务：刷新页面后靠 id 或 latest 接口按用户恢复。 */
export interface InterviewPlanJob<TResult = InterviewPlan | GeneratedInterviewJD> {
  id: string;
  kind: InterviewPlanJobKind;
  status: InterviewPlanJobStatus;
  /** queued / starting / web_search / bank / generating / retry_wait / done / failed */
  stage: string;
  error: string;
  attempts: number;
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  /** 本地模型流式生成中的累计原始输出（完成/失败/重试后清空）。 */
  progressText?: string;
  result: TResult | null;
  /** 本次任务提交时选择的模型通道（auto / local / external）。 */
  llmProvider?: InterviewPlanLLMProvider;
  /** 显式通道下指定的模型名；空字符串表示跟随该通道设置里的模型。 */
  llmModel?: string;
  /** 单任务详情接口返回的提交参数；历史「复用参数」靠它回填。 */
  payload?: InterviewPlanJobPayload;
  /** 仅提交接口返回：命中了同用户同类型的活跃任务，没有重复扣额度。 */
  deduped?: boolean;
  /** 命中出题结果缓存：直接复用上次结果，未调用模型、未扣 AI 额度。 */
  cacheHit?: boolean;
  reusedFromJobId?: string | null;
  promptVersion?: string | null;
  resultVersion?: string | null;
}

/** 历史列表项：不包含完整结果、JD 与简历正文，列表更轻。 */
export interface InterviewPlanHistoryItem {
  id: string;
  kind: InterviewPlanJobKind;
  status: InterviewPlanJobStatus;
  stage: string;
  error: string;
  attempts: number;
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  company: string;
  role: string;
  salary: string;
  durationMinutes: number | null;
  questionCount: number;
  title: string;
  hasResult: boolean;
  llmProvider?: InterviewPlanLLMProvider;
  llmModel?: string;
  /** 实际产出结果的模型通道与模型名（完成后才有值）。 */
  provider?: string;
  model?: string;
}

export interface InterviewPlanJobLogItem {
  id: number;
  jobId: string;
  level: 'info' | 'warning' | 'error';
  event: string;
  eventLabel: string;
  message: string;
  detail: Record<string, unknown> | null;
  createdAt: string | null;
}

export interface InterviewPlanHistoryResponse {
  items: InterviewPlanHistoryItem[];
  total: number;
  limit: number;
  offset: number;
}

export function isInterviewPlanJobActive(
  job: Pick<InterviewPlanJob, 'status'> | null | undefined,
): boolean {
  return job?.status === 'queued' || job?.status === 'running';
}

/** 提交 JD 生成任务：后端入队后立即返回 job，耗时生成在 interview-worker 里跑。 */
export async function submitInterviewJDJob(input: {
  company: string;
  role: string;
  salary: string;
  extra?: string;
  llmProvider?: InterviewPlanLLMProvider;
  llmModel?: string;
}): Promise<InterviewPlanJob<GeneratedInterviewJD>> {
  return apiFetch<InterviewPlanJob<GeneratedInterviewJD>>('/api/interview/plan/jd', {
    method: 'POST',
    body: JSON.stringify({
      company: input.company,
      role: input.role,
      salary: input.salary,
      extra: input.extra ?? '',
      llm_provider: input.llmProvider ?? 'auto',
      llm_model: input.llmModel ?? '',
    }),
    // 只负责入队（真正的生成在后台 worker 跑，计划最多 15 分钟、JD 10 分钟），60s 足够覆盖建任务与投递
    timeoutMs: 60000,
  });
}

/** 提交模拟面试计划任务：后端入队后立即返回 job，刷新页面不会把任务冲散。 */
export async function submitInterviewPlanJob(input: {
  company: string;
  role: string;
  salary: string;
  jd: string;
  resume: string;
  durationMinutes: number;
  styles: InterviewPlanStyle[];
  llmProvider?: InterviewPlanLLMProvider;
  llmModel?: string;
  planMode?: 'standard' | 'full';
  fullCategory?: string;
}): Promise<InterviewPlanJob<InterviewPlan>> {
  return apiFetch<InterviewPlanJob<InterviewPlan>>('/api/interview/plan/generate', {
    method: 'POST',
    body: JSON.stringify({
      company: input.company,
      role: input.role,
      salary: input.salary,
      jd: input.jd,
      resume: input.resume,
      duration_minutes: input.durationMinutes,
      styles: input.styles,
      llm_provider: input.llmProvider ?? 'auto',
      llm_model: input.llmModel ?? '',
      plan_mode: input.planMode ?? 'standard',
      full_category: input.fullCategory ?? '',
    }),
    timeoutMs: 60000,
  });
}

/** 轮询单个任务状态。必须关闭 GET 短缓存，否则 2.5s 内会拿到旧状态。 */
export async function fetchInterviewPlanJob<T = InterviewPlan | GeneratedInterviewJD>(
  jobId: string,
): Promise<InterviewPlanJob<T>> {
  return apiFetch<InterviewPlanJob<T>>(`/api/interview/plan/jobs/${encodeURIComponent(jobId)}`, {
    cacheTtlMs: 0,
    timeoutMs: 30000,
  });
}

/** 当前登录用户在该类型下最新的任务，用于页面刷新/重开后恢复进度或结果。 */
export async function fetchLatestInterviewPlanJob<T = InterviewPlan | GeneratedInterviewJD>(
  kind: InterviewPlanJobKind,
): Promise<{ job: InterviewPlanJob<T> | null }> {
  return apiFetch<{ job: InterviewPlanJob<T> | null }>(
    `/api/interview/plan/jobs/latest?kind=${encodeURIComponent(kind)}`,
    { cacheTtlMs: 0, timeoutMs: 30000 },
  );
}

/** 当前用户的历史生成记录（按创建时间倒序分页）。 */
export async function fetchInterviewPlanHistory(input?: {
  kind?: InterviewPlanJobKind;
  status?: InterviewPlanJobStatus;
  limit?: number;
  offset?: number;
}): Promise<InterviewPlanHistoryResponse> {
  const params = new URLSearchParams();
  if (input?.kind) params.set('kind', input.kind);
  if (input?.status) params.set('status', input.status);
  if (input?.limit != null) params.set('limit', String(input.limit));
  if (input?.offset != null) params.set('offset', String(input.offset));
  const query = params.toString();
  return apiFetch<InterviewPlanHistoryResponse>(
    `/api/interview/plan/jobs${query ? `?${query}` : ''}`,
    { cacheTtlMs: 0, timeoutMs: 30000 },
  );
}

/** 单个任务的生成事件日志（提交/阶段/重试/失败/完成）。 */
export async function fetchInterviewPlanJobLogs(
  jobId: string,
): Promise<{ jobId: string; items: InterviewPlanJobLogItem[] }> {
  return apiFetch<{ jobId: string; items: InterviewPlanJobLogItem[] }>(
    `/api/interview/plan/jobs/${encodeURIComponent(jobId)}/logs`,
    { cacheTtlMs: 0, timeoutMs: 30000 },
  );
}

/** 删除已结束的历史任务（后端会一并清理日志；生成中的任务返回 409）。 */
export async function deleteInterviewPlanJob(
  jobId: string,
): Promise<{ ok: boolean; deletedId: string }> {
  return apiFetch<{ ok: boolean; deletedId: string }>(
    `/api/interview/plan/jobs/${encodeURIComponent(jobId)}`,
    { method: 'DELETE', timeoutMs: 30000 },
  );
}

export type InterviewArchiveKind = 'jd' | 'bank' | 'resume';

/** 资料档案内容：JD 正文+生成元信息 / 结构化面试计划题库 / 简历正文。 */
export interface InterviewArchiveContent {
  jd?: string;
  extra?: string;
  jdMeta?: GeneratedInterviewJD | null;
  plan?: InterviewPlan;
  resume?: string;
  fileName?: string;
}

export interface InterviewArchiveItem {
  id: string;
  kind: InterviewArchiveKind;
  kindLabel: string;
  title: string;
  company: string;
  role: string;
  salary: string;
  summary: string;
  questionCount: number;
  sourceJobId: string | null;
  createdAt: string | null;
  updatedAt: string | null;
  /** 仅详情/保存接口返回完整正文；列表项不含。 */
  content?: InterviewArchiveContent;
  deduped?: boolean;
}

export interface InterviewArchiveListResponse {
  items: InterviewArchiveItem[];
  total: number;
  limit: number;
  offset: number;
}

/** 当前用户的资料档案列表（JD / 题库 / 简历），按时间倒序分页。 */
export async function fetchInterviewArchives(input?: {
  kind?: InterviewArchiveKind;
  limit?: number;
  offset?: number;
}): Promise<InterviewArchiveListResponse> {
  const params = new URLSearchParams();
  if (input?.kind) params.set('kind', input.kind);
  if (input?.limit != null) params.set('limit', String(input.limit));
  if (input?.offset != null) params.set('offset', String(input.offset));
  const query = params.toString();
  return apiFetch<InterviewArchiveListResponse>(
    `/api/interview/archives${query ? `?${query}` : ''}`,
    { cacheTtlMs: 0, timeoutMs: 30000 },
  );
}

/** 读取单份档案的完整内容（用于载入表单或查看题库）。 */
export async function fetchInterviewArchive(archiveId: string): Promise<InterviewArchiveItem> {
  return apiFetch<InterviewArchiveItem>(
    `/api/interview/archives/${encodeURIComponent(archiveId)}`,
    { cacheTtlMs: 0, timeoutMs: 30000 },
  );
}

/** 手动保存一份档案；同类型同内容后端会复用已有记录并返回 deduped=true。 */
export async function saveInterviewArchive(input: {
  kind: InterviewArchiveKind;
  title?: string;
  company?: string;
  role?: string;
  salary?: string;
  jd?: string;
  extra?: string;
  resume?: string;
  fileName?: string;
  plan?: InterviewPlan;
}): Promise<InterviewArchiveItem> {
  return apiFetch<InterviewArchiveItem>('/api/interview/archives', {
    method: 'POST',
    body: JSON.stringify({
      kind: input.kind,
      title: input.title ?? '',
      company: input.company ?? '',
      role: input.role ?? '',
      salary: input.salary ?? '',
      jd: input.jd,
      extra: input.extra ?? '',
      resume: input.resume,
      fileName: input.fileName ?? '',
      plan: input.plan,
    }),
    timeoutMs: 30000,
  });
}

/** 删除当前用户的单份资料档案（不影响生成任务历史）。 */
export async function deleteInterviewArchive(
  archiveId: string,
): Promise<{ ok: boolean; deletedId: string }> {
  return apiFetch<{ ok: boolean; deletedId: string }>(
    `/api/interview/archives/${encodeURIComponent(archiveId)}`,
    { method: 'DELETE', timeoutMs: 30000 },
  );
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

export interface AddInterviewQuestionInput {
  question: string;
  title?: string;
  type?: string;
  difficulty?: string;
  referenceAnswer?: string;
  answerOutline?: string[];
  assess?: string[];
  followUps?: string[];
  tags?: string[];
  why?: string;
  company?: string;
  role?: string;
  planTitle?: string;
  sourceJobId?: string;
}

/** 把模拟面试计划里的生成题加入当前用户的题库新题区；同一题干会幂等返回已有题。 */
export async function addInterviewQuestion(input: AddInterviewQuestionInput): Promise<{
  created: boolean;
  item: InterviewQuestion;
}> {
  return apiFetch<{ created: boolean; item: InterviewQuestion }>('/api/interview/questions', {
    method: 'POST',
    body: JSON.stringify(input),
  });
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
