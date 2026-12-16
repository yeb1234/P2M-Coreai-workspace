export type InterviewGroupKey = 'custom' | 'complete' | 'agent' | 'llm' | 'backend' | 'delivery' | 'bonus';

export type InterviewQuestionType =
  | 'concept'
  | 'code'
  | 'handwrite'
  | 'debug'
  | 'scenario'
  | 'compare'
  | 'troubleshoot'
  | 'system'
  | 'project'
  | 'behavioral';

export type InterviewSource = '书B' | '书C' | '书D' | '补充' | '项目' | '个人项目' | 'AI生成' | '完整版';

/** 三大入口：常规题 / 我的项目追问 / 手撕代码。 */
export type InterviewTrack = 'general' | 'project' | 'handwrite';

export interface InterviewQuestion {
  id: string;
  group: InterviewGroupKey;
  groupLabel: string;
  resumeGroup: string;
  resumeGroupLabel: string;
  /** 项目追问才有值，用于按真实项目归组。 */
  projectId?: string | null;
  track?: InterviewTrack;
  type: InterviewQuestionType;
  difficulty: string;
  source: InterviewSource;
  bookId: 'B' | 'C' | 'D' | null;
  bookPage: number | null;
  chapter: string;
  title: string;
  question: string;
  /** 学习/看书场景的完整详解；模拟面试评分也以它作为校准材料。 */
  answer: string;
  /** 面试口述版：更短、可直接说出口；没有时前端回退到 answer。 */
  oralAnswer?: string;
  /** 当时项目背景/题干指代消歧，避免旧题里的简称和当前项目对不上。 */
  contextNote?: string;
  followUps: string[];
  rubric: string[];
  tags: string[];
  bookTitle?: string | null;
  /** 用户从模拟面试计划加入题库的新题，zone='new'；静态题库没有该字段。 */
  zone?: 'new' | 'main';
  createdAt?: string | null;
  updatedAt?: string | null;
}

/** 列表/搜索用的轻量题目：不含参考答案、rubric 和追问。 */
export type InterviewQuestionSummary = Omit<
  InterviewQuestion,
  'answer' | 'oralAnswer' | 'contextNote' | 'followUps' | 'rubric'
>;

export interface InterviewLibraryMeta {
  version: string;
  count: number;
  knowledgeCount: number;
  groups: Record<string, string>;
  resumeGroups: Record<string, string>;
  sourceCounts: Record<string, number>;
  typeCounts: Record<string, number>;
  groupCounts: Record<string, number>;
  trackCounts?: Record<string, number>;
  projectCounts?: Record<string, number>;
}

export interface InterviewQuestionPage {
  version: string;
  total: number;
  offset: number;
  limit: number;
  items: InterviewQuestionSummary[];
}

export interface KnowledgeSummary {
  id: string;
  category: string;
  title: string;
  subtitle: string;
  readingMinutes: number;
  tags: string[];
  summary: string;
  relatedQuestions: string[];
}

export interface InterviewSearchPayload {
  version: string;
  query: string;
  questions: InterviewQuestionSummary[];
  knowledge: KnowledgeSummary[];
}

export interface InterviewBank {
  version: number;
  generated_from: string[];
  groups: Record<InterviewGroupKey, string>;
  resumeGroups: Record<string, string>;
  count: number;
  questions: InterviewQuestion[];
}

export interface InterviewState {
  questionId: string;
  starred: boolean;
  mastered: boolean;
  confidence: number;
  lastScore: number | null;
  practiceCount: number;
  lastPracticedAt: string | null;
}

export interface InterviewDimension {
  name: string;
  score: number;
  comment: string;
}

export interface InterviewEvaluation {
  attemptId?: string;
  score: number;
  verdict: 'pass' | 'borderline' | 'fail';
  dimensions: InterviewDimension[];
  strengths: string[];
  gaps: string[];
  rewrite: string;
  followUps: string[];
  provider?: string;
  model?: string;
  latencyMs?: number;
  state?: InterviewState;
  quota?: { used: number; limit: number };
}

export interface InterviewStats {
  totalAttempts: number;
  distinctQuestions: number;
  avgScore: number | null;
  todayAttempts: number;
  mastered: number;
  starred: number;
  days: Array<{ date: string; count: number }>;
}

export interface InterviewAttempt {
  id: string;
  questionId: string;
  questionTitle: string;
  score: number | null;
  verdict: string | null;
  createdAt: string | null;
  mode: string;
}

export type QuestionReportReason =
  | 'stem'
  | 'ambiguous'
  | 'answer'
  | 'rubric'
  | 'classification'
  | 'typo'
  | 'other';

export interface InterviewQuestionReport {
  id: string;
  questionId: string;
  questionTitle: string;
  reason: QuestionReportReason;
  detail: string;
  status: 'open' | 'fixed' | 'ignored';
  createdAt: string | null;
  resolvedAt: string | null;
}

export interface KbBaselineDimension {
  key: string;
  name: string;
  weight: number;
  score: number;
  note: string;
}

export interface KbBaseline {
  projectName: string;
  subtitle: string;
  version: string;
  limits: string[];
  overall: number;
  dimensions: KbBaselineDimension[];
}

export interface KbCompareDimension {
  key: string;
  name: string;
  weight: number;
  baselineScore: number;
  candidateScore: number;
  delta: number;
  winner: 'mine' | 'candidate' | 'tie';
  comment: string;
  baselineNote: string;
}

export interface KbCompareResult {
  baseline: KbBaseline;
  candidateScore: number;
  winner: 'mine' | 'candidate' | 'tie';
  margin: number;
  dimensions: KbCompareDimension[];
  summary: string;
  candidateStrengths: string[];
  candidateGaps: string[];
  nextActions: string[];
  baselineAdvantages: Array<{ name: string; delta: number }>;
  candidateAdvantages: Array<{ name: string; delta: number }>;
  provider?: string;
  model?: string;
  latencyMs?: number;
  quota?: { used: number; limit: number };
}

export interface BookTocEntry {
  id: string;
  title: string;
  page: number;
}

export interface BookPage {
  n: number;
  text?: string;
  [key: string]: unknown;
}

export interface BookData {
  id: string;
  title: string;
  subtitle?: string;
  kind?: string;
  page_count: number;
  toc: BookTocEntry[];
  pages: BookPage[];
}

export interface BookIndexItem {
  id: string;
  title: string;
  subtitle?: string;
  kind?: string;
  page_count?: number;
  toc_count?: number;
  file: string;
}

/** 上传简历文件后由后端解析出的可编辑文本。 */
export interface ParsedResumeUpload {
  fileName: string;
  format: 'markdown' | 'text' | 'docx' | 'pdf';
  text: string;
  chars: number;
  originalChars: number;
  truncated: boolean;
}

export interface KnowledgeSource {
  title: string;
  url: string;
}

export interface KnowledgeArticle {
  id: string;
  category: string;
  title: string;
  subtitle: string;
  readingMinutes: number;
  tags: string[];
  summary: string;
  body: string;
  sources: KnowledgeSource[];
  relatedQuestions: string[];
}

export interface KnowledgeBase {
  version: number;
  generated_from: string[];
  count: number;
  articles: KnowledgeArticle[];
}

/* ── AI 模拟面试计划（JD 生成 + 联网检索 + 结构化计划） ── */

export type InterviewPlanStyle = 'scenario' | 'handwrite' | 'basic' | 'advanced' | 'project';

export interface InterviewPlanSource {
  title: string;
  url: string;
  hostname: string;
  snippet: string;
}

export interface InterviewPlanWebSearchInfo {
  used: boolean;
  provider: string;
  queries: string[];
  sourceCount: number;
  error: string;
}

export interface GeneratedInterviewJD {
  jd: string;
  sources: InterviewPlanSource[];
  webSearch: InterviewPlanWebSearchInfo;
  provider?: string;
  model?: string;
  latencyMs?: number;
  quota?: { used: number; limit: number };
}

export interface InterviewPlanQuestion {
  order: number;
  type: string;
  typeLabel: string;
  difficulty: '基础' | '中档' | '高级' | string;
  minutes: number;
  question: string;
  why: string;
  assess: string[];
  followUps: string[];
  /** 可直接照读的参考答案；旧缓存计划可能没有，用 answerOutline 兜底。 */
  referenceAnswer?: string;
  answerOutline: string[];
  /** 复用了本应用个人题库里的题时，模型回填的题库 id；新题为空。 */
  bankQuestionId?: string;
}

export interface InterviewPlanBankReference {
  id: string;
  title: string;
  question: string;
  track: string;
  trackLabel: string;
  type: string;
  typeLabel: string;
  difficulty: string;
  projectId?: string | null;
  tags: string[];
}

export interface InterviewPlanTimelineItem {
  phase: string;
  minutes: number;
  goal: string;
  questionCount: number;
}

export interface InterviewPlanWeight {
  name: string;
  weight: number;
  reason: string;
}

export type InterviewPlanMode = 'standard' | 'full';

export interface InterviewPlan {
  title: string;
  generatedAt: string;
  company: string;
  role: string;
  salary: string;
  durationMinutes: number;
  targetQuestionCount: number;
  /** standard：按时长估算题数；full：超全学习版，LLM 决定题数、不设固定上限。 */
  planMode?: InterviewPlanMode;
  fullCategory?: string;
  fullCategoryLabel?: string;
  fullBatchCount?: number;
  styleLabels: string[];
  candidateSummary: string;
  jobSummary: string;
  strategy: string;
  competencyWeights: InterviewPlanWeight[];
  timeline: InterviewPlanTimelineItem[];
  questions: InterviewPlanQuestion[];
  resumeRisks: string[];
  tips: string[];
  closingQuestions: string[];
  sources: InterviewPlanSource[];
  webSearch: InterviewPlanWebSearchInfo;
  /** 同一应用个人题库里检索出的参考题（plan 生成时自动带入 prompt）。 */
  bankReferences?: InterviewPlanBankReference[];
  bankCitedCount?: number;
  bankTotal?: number;
  provider?: string;
  model?: string;
  latencyMs?: number;
  quota?: { used: number; limit: number };
}
