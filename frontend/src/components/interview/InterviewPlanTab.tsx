import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  BookMarked,
  Briefcase,
  Building2,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardList,
  Clock3,
  Cloud,
  Cpu,
  Download,
  Eye,
  FileText,
  Globe,
  History,
  Layers,
  Lightbulb,
  ListChecks,
  MessageSquare,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  Star,
  Target,
  Trash2,
  Upload,
  Wallet,
  X,
} from 'lucide-react';
import type {
  GeneratedInterviewJD,
  InterviewPlan,
  InterviewPlanQuestion,
  InterviewPlanStyle,
} from '../../data/interview/types';
import {
  DEFAULT_AGENT_JD,
  DEFAULT_CANDIDATE_RESUME,
  DEFAULT_PLAN_COMPANY,
  DEFAULT_PLAN_ROLE,
  DEFAULT_PLAN_SALARY,
  DEFAULT_RESUME_VERSION_LABEL,
  isLegacyDefaultResume,
} from '../../data/interview/planDefaults';
import {
  addInterviewQuestion,
  deleteInterviewArchive,
  deleteInterviewPlanJob,
  fetchInterviewArchive,
  fetchInterviewArchives,
  fetchInterviewPlanHistory,
  fetchInterviewPlanJob,
  fetchInterviewPlanJobLogs,
  fetchLatestInterviewPlanJob,
  isInterviewPlanJobActive,
  parseResumeFile,
  saveInterviewArchive,
  submitInterviewJDJob,
  submitInterviewPlanJob,
  type InterviewArchiveItem,
  type InterviewArchiveKind,
  type InterviewPlanHistoryItem,
  type InterviewPlanJob,
  type InterviewPlanJobLogItem,
  type InterviewPlanJobStatus,
  type InterviewPlanLLMProvider,
} from '../../lib/interviewApi';
import {
  fetchAssistantLlmOptions,
  type AssistantLlmOptionsDto,
} from '../../lib/videoApi';
import {
  DEFAULT_PLAN_STYLES,
  PLAN_STYLE_OPTIONS,
  buildInterviewPlanHtml,
  buildInterviewPlanMarkdown,
  buildPlanFilename,
  downloadTextFile,
  estimatePlanQuestionCount,
  normalizePlanStyles,
  resolveInterviewPlanExportPalette,
} from '../../lib/interviewPlanExport';
import { userScopedStorage } from '../../lib/userScopedStorage';
import {
  normalizePlanQuestionFavoriteKey,
  readPlanQuestionBankAdds,
  readPlanQuestionFavorites,
  writePlanQuestionBankAdds,
  writePlanQuestionFavorites,
  type PlanQuestionBankAddMap,
  type PlanQuestionFavoriteMap,
} from '../../lib/interviewPlanFavorites';
import { useInterviewContextStore } from '../../stores/interviewContextStore';
import { FULL_BANK_COUNTS } from '../../data/interview/bankCounts';
import './InterviewPlanTab.css';

const STORAGE_KEY = 'p2.interview.plan.v1';
const DURATION_OPTIONS = [30, 45, 60, 90, 120];
const RESUME_ACCEPT = '.md,.markdown,.txt,.docx,.pdf';
const RESUME_MAX_BYTES = 5 * 1024 * 1024;
const PLAN_JOB_POLL_MS = 2000;
const PLAN_JOB_POLL_RETRY_MS = 3000;
const PLAN_JOB_MAX_POLL_FAILURES = 5;
const HISTORY_PAGE_SIZE = 8;
const HISTORY_LOG_POLL_MS = 3000;
const ARCHIVE_PAGE_SIZE = 8;

const LLM_PROVIDER_OPTIONS: Array<{
  value: InterviewPlanLLMProvider;
  label: string;
  hint: string;
}> = [
  { value: 'auto', label: '自动策略', hint: '跟随系统双通道设置' },
  { value: 'local', label: '本地 LLM', hint: '本机显卡 · 隐私且免费' },
  { value: 'external', label: '外部 LLM', hint: '更强 · 优先排题质量' },
];

const FALLBACK_INTERVIEW_MODEL_PRESETS = [
  { id: 'local-qwen4', provider: 'local' as const, model: '', label: '本地 Qwen4', note: '本地免费 · 主力' },
  { id: 'deepseek-v4.1', provider: 'external' as const, model: 'deepseek-v4.1-flash-1017', label: 'DeepSeek V4.1 Flash', note: '外部主力 · 排题稳定' },
  { id: 'qwen3.8-27b', provider: 'external' as const, model: 'qwen3.8-27b', label: 'Qwen3.8 27B', note: '端砚备选 · 出题快' },
];

function normalizeLLMProvider(value: unknown): InterviewPlanLLMProvider {
  return value === 'local' || value === 'external' ? value : 'auto';
}

function llmProviderLabel(value: string | null | undefined): string {
  if (value === 'local') return '本地 LLM';
  if (value === 'external') return '外部 LLM';
  return '自动策略';
}

/** 页面顶部「快捷出题」按钮带过来的请求：进入计划页后按指定通道直接提交。 */
export interface InterviewPlanQuickRequest {
  provider: 'local' | 'external';
  nonce: number;
}

const ARCHIVE_KIND_LABELS: Record<InterviewArchiveKind, string> = {
  jd: 'JD 档案',
  bank: '题库档案',
  resume: '简历档案',
};
const ARCHIVE_EMPTY_HINT: Record<InterviewArchiveKind, string> = {
  jd: '还没有 JD 档案。点「存入 JD 档案」或生成一次 JD，就会出现在这里。',
  bank: '还没有题库档案。生成一次模拟面试计划会自动归档，也可以点结果区的「存入题库档案」。',
  resume: '还没有简历档案。上传简历文件会自动归档，也可以点「存入简历档案」保存当前内容。',
};

const HISTORY_KIND_LABELS: Record<'all' | 'plan' | 'jd', string> = {
  all: '全部',
  plan: '面试计划',
  jd: 'JD 生成',
};
const HISTORY_STATUS_LABELS: Record<InterviewPlanJobStatus, string> = {
  queued: '排队中',
  running: '生成中',
  done: '已完成',
  failed: '失败',
  cancelled: '已取消',
};
const HISTORY_STATUS_OPTIONS: Array<{ value: 'all' | InterviewPlanJobStatus; label: string }> = [
  { value: 'all', label: '全部状态' },
  { value: 'running', label: '生成中' },
  { value: 'queued', label: '排队中' },
  { value: 'done', label: '已完成' },
  { value: 'failed', label: '失败' },
  { value: 'cancelled', label: '已取消' },
];

function formatHistoryTime(value: string | null): string {
  if (!value) return '时间未知';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

function formatLogTime(value: string | null): string {
  if (!value) return '--:--:--';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  });
}

/** 后台任务阶段 → 页面步骤条下标（0/1/2） */
const PLAN_STAGE_STEP: Record<string, number> = {
  queued: 0,
  starting: 0,
  web_search: 0,
  bank: 1,
  generating: 2,
  retry_wait: 0,
};
const JD_STAGE_STEP: Record<string, number> = {
  queued: 0,
  starting: 0,
  web_search: 0,
  generating: 1,
  retry_wait: 0,
};
/** 超全学习版内置完整题库备选：四类已预先做好并导入题库，其他岗位由用户贴 JD 现场分段生成。 */
export const FULL_PLAN_PRESETS: Array<{
  id: string;
  label: string;
  role: string;
  count: number;
  desc: string;
}> = [
  {
    id: 'full-agent-dev',
    label: '常规 Agent 开发',
    role: 'AI Agent / LLM 应用开发工程师',
    count: FULL_BANK_COUNTS['full-agent-dev'] ?? 0,
    desc: 'RAG、工具调用、Agent 编排、评测与工程化',
  },
  {
    id: 'full-agent-fde',
    label: '常规 Agent FDE',
    role: 'AI Agent FDE（前沿部署工程师）',
    count: FULL_BANK_COUNTS['full-agent-fde'] ?? 0,
    desc: '需求发现、现场交付、排障、采用率与私有化',
  },
  {
    id: 'full-manufacturing-fde',
    label: '制造业 FDE',
    role: '制造业 AI Agent FDE',
    count: FULL_BANK_COUNTS['full-manufacturing-fde'] ?? 0,
    desc: 'MES/QMS/ERP、工业数据、质检与车间落地',
  },
  {
    id: 'full-local-llm',
    label: '本地大模型与端侧部署',
    role: '本地大模型与端侧应用工程师 / AI Agent FDE',
    count: FULL_BANK_COUNTS['full-local-llm'] ?? 0,
    desc: '开源模型、量化显存、本地推理、端侧与私有化交付',
  },
];

const PLAN_STAGE_LABEL: Record<string, string> = {
  queued: '已进入队列，等待后台面试计划 worker 接单',
  starting: '后台 worker 已接单，准备开始生成',
  web_search: '① 联网检索岗位资料',
  bank: '② 检索个人题库参考题',
  generating: '③ LLM 正在生成结构化题目（长计划可能需要几分钟）',
  retry_wait: '上一次尝试失败，已自动重新排队重试',
};
const JD_STAGE_LABEL: Record<string, string> = {
  queued: '已进入队列，等待后台面试计划 worker 接单',
  starting: '后台 worker 已接单，准备开始生成',
  web_search: '① 联网检索岗位职责与技能要求',
  generating: '② LLM 正在生成 Markdown JD',
  retry_wait: '上一次尝试失败，已自动重新排队重试',
};

interface SavedPlanState {
  company: string;
  role: string;
  salary: string;
  extra: string;
  jd: string;
  resume: string;
  durationMinutes: number;
  planMode: 'standard' | 'full';
  fullCategory: string;
  styles: InterviewPlanStyle[];
  llmProvider: InterviewPlanLLMProvider;
  /** 显式通道下指定的出题模型；空表示跟随该通道设置里的模型。 */
  llmModel: string;
  plan: InterviewPlan | null;
  jdMeta: GeneratedInterviewJD | null;
  /** 最近一次提交/恢复的后台任务 id（按用户隔离存 localStorage，用于刷新后判断是否已应用过） */
  planJobId: string | null;
  jdJobId: string | null;
}

function defaultState(): SavedPlanState {
  return {
    company: DEFAULT_PLAN_COMPANY,
    role: DEFAULT_PLAN_ROLE,
    salary: DEFAULT_PLAN_SALARY,
    extra: '',
    jd: DEFAULT_AGENT_JD,
    resume: DEFAULT_CANDIDATE_RESUME,
    durationMinutes: 60,
    planMode: 'standard',
    fullCategory: 'custom',
    styles: [...DEFAULT_PLAN_STYLES],
    llmProvider: 'auto',
    llmModel: '',
    plan: null,
    jdMeta: null,
    planJobId: null,
    jdJobId: null,
  };
}

function readSavedState(): SavedPlanState {
  const fallback = defaultState();
  try {
    const raw = userScopedStorage.getItem(STORAGE_KEY);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Partial<SavedPlanState>;
    if (!parsed || typeof parsed !== 'object') return fallback;
    const savedResume = typeof parsed.resume === 'string' ? parsed.resume : fallback.resume;
    const resume = isLegacyDefaultResume(savedResume) ? fallback.resume : savedResume;
    return {
      company: typeof parsed.company === 'string' ? parsed.company : fallback.company,
      role: typeof parsed.role === 'string' ? parsed.role : fallback.role,
      salary: typeof parsed.salary === 'string' ? parsed.salary : fallback.salary,
      extra: typeof parsed.extra === 'string' ? parsed.extra : '',
      jd: typeof parsed.jd === 'string' ? parsed.jd : fallback.jd,
      resume,
      durationMinutes:
        typeof parsed.durationMinutes === 'number' && Number.isFinite(parsed.durationMinutes)
          ? Math.max(20, Math.min(180, parsed.durationMinutes))
          : fallback.durationMinutes,
      planMode: parsed.planMode === 'full' ? 'full' : 'standard',
      fullCategory: typeof parsed.fullCategory === 'string' && parsed.fullCategory.trim()
        ? parsed.fullCategory.trim()
        : 'custom',
      styles: Array.isArray(parsed.styles)
        ? normalizePlanStyles(parsed.styles as InterviewPlanStyle[])
        : fallback.styles,
      llmProvider: normalizeLLMProvider(parsed.llmProvider),
      llmModel: typeof parsed.llmModel === 'string' ? parsed.llmModel.trim().slice(0, 120) : '',
      plan:
        parsed.plan && Array.isArray(parsed.plan.questions) && parsed.plan.questions.length
          ? parsed.plan
          : null,
      jdMeta: parsed.jdMeta && typeof parsed.jdMeta === 'object' ? parsed.jdMeta : null,
      planJobId: typeof parsed.planJobId === 'string' ? parsed.planJobId : null,
      jdJobId: typeof parsed.jdJobId === 'string' ? parsed.jdJobId : null,
    };
  } catch {
    return fallback;
  }
}

function errText(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

function typeTone(type: string): string {
  if (type === 'project') return 'is-project';
  if (type === 'handwrite') return 'is-handwrite';
  if (type === 'scenario' || type === 'system') return 'is-scenario';
  if (type === 'troubleshoot' || type === 'debug') return 'is-trouble';
  return 'is-concept';
}

export const InterviewPlanTab: React.FC<{
  quickRequest?: InterviewPlanQuickRequest | null;
  onQuickRequestHandled?: (nonce: number) => void;
  onOpenFullBank?: (categoryId: string) => void;
}> = ({ quickRequest, onQuickRequestHandled, onOpenFullBank }) => {
  const initialRef = useRef<SavedPlanState | null>(null);
  if (!initialRef.current) initialRef.current = readSavedState();
  const initial = initialRef.current;

  const [company, setCompany] = useState(initial.company);
  const [role, setRole] = useState(initial.role);
  const [salary, setSalary] = useState(initial.salary);
  const [extra, setExtra] = useState(initial.extra);
  const [jd, setJd] = useState(initial.jd);
  const [resume, setResume] = useState(initial.resume);
  const [resumeSourceName, setResumeSourceName] = useState('');
  const [durationMinutes, setDurationMinutes] = useState(initial.durationMinutes);
  const [planMode, setPlanMode] = useState<'standard' | 'full'>(initial.planMode);
  const [fullCategory, setFullCategory] = useState(initial.fullCategory);
  const [styles, setStyles] = useState<InterviewPlanStyle[]>(initial.styles);
  const [llmProvider, setLlmProvider] = useState<InterviewPlanLLMProvider>(initial.llmProvider);
  const [llmModel, setLlmModel] = useState(initial.llmModel);
  const [llmOptions, setLlmOptions] = useState<AssistantLlmOptionsDto | null>(null);
  const [plan, setPlan] = useState<InterviewPlan | null>(initial.plan);
  const [jdMeta, setJdMeta] = useState<GeneratedInterviewJD | null>(initial.jdMeta);
  // 生成题星标收藏（按当前用户存在本机浏览器，不影响题库状态）
  const [planQuestionFavorites, setPlanQuestionFavorites] = useState<PlanQuestionFavoriteMap>(
    () => readPlanQuestionFavorites(),
  );
  const [starredOnly, setStarredOnly] = useState(false);
  // 生成题「加入题库」记录：和后端新题区对齐，按当前用户存在本机浏览器
  const [planQuestionAdds, setPlanQuestionAdds] = useState<PlanQuestionBankAddMap>(
    () => readPlanQuestionBankAdds(),
  );
  const [addingQuestionKey, setAddingQuestionKey] = useState('');
  const [addingAllToBank, setAddingAllToBank] = useState(false);

  const [planJob, setPlanJob] = useState<InterviewPlanJob<InterviewPlan> | null>(null);
  const [jdJob, setJdJob] = useState<InterviewPlanJob<GeneratedInterviewJD> | null>(null);
  const [planJobId, setPlanJobId] = useState<string | null>(initial.planJobId);
  const [jdJobId, setJdJobId] = useState<string | null>(initial.jdJobId);
  const [parsingResume, setParsingResume] = useState(false);
  const resumeFileRef = useRef<HTMLInputElement | null>(null);
  const streamPreviewRef = useRef<HTMLPreElement | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [previewHtml, setPreviewHtml] = useState('');

  // 历史记录与生成日志：列表独立于当前结果，查看/复用/删除都走当前用户接口。
  // 两个列表默认收起，避免把下方生成的面试题一直挤到页面很下面。
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyKind, setHistoryKind] = useState<'all' | 'plan' | 'jd'>('all');
  const [historyStatus, setHistoryStatus] = useState<'all' | InterviewPlanJobStatus>('all');
  const [historyItems, setHistoryItems] = useState<InterviewPlanHistoryItem[]>([]);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyMoreLoading, setHistoryMoreLoading] = useState(false);
  const [historyError, setHistoryError] = useState('');
  const [historyViewingId, setHistoryViewingId] = useState<string | null>(null);
  const [historyReusingId, setHistoryReusingId] = useState<string | null>(null);
  const [historyDeletingId, setHistoryDeletingId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [expandedLogId, setExpandedLogId] = useState<string | null>(null);
  const [jobLogs, setJobLogs] = useState<InterviewPlanJobLogItem[]>([]);
  const [logsLoading, setLogsLoading] = useState(false);
  const [logsError, setLogsError] = useState('');
  const [logsNonce, setLogsNonce] = useState(0);
  const historyItemsRef = useRef<InterviewPlanHistoryItem[]>([]);
  const historyRequestRef = useRef(0);
  const historyActionTokenRef = useRef(0);
  const logsRequestRef = useRef(0);
  const loadHistoryRef = useRef<(
    mode?: 'reset' | 'more',
  ) => Promise<void>>(async () => undefined);

  // 资料档案：JD / 生成题库 / 候选人简历三类独立存档，按当前用户隔离。
  const [archivesOpen, setArchivesOpen] = useState(false);
  const [archiveKind, setArchiveKind] = useState<InterviewArchiveKind>('jd');
  const [archiveItems, setArchiveItems] = useState<InterviewArchiveItem[]>([]);
  const [archiveTotal, setArchiveTotal] = useState(0);
  const [archiveLoading, setArchiveLoading] = useState(false);
  const [archiveMoreLoading, setArchiveMoreLoading] = useState(false);
  const [archiveError, setArchiveError] = useState('');
  const [archiveSaving, setArchiveSaving] = useState<InterviewArchiveKind | null>(null);
  const [archiveViewingId, setArchiveViewingId] = useState<string | null>(null);
  const [archiveDeletingId, setArchiveDeletingId] = useState<string | null>(null);
  const [confirmArchiveDeleteId, setConfirmArchiveDeleteId] = useState<string | null>(null);
  const archiveItemsRef = useRef<InterviewArchiveItem[]>([]);
  const archiveRequestRef = useRef(0);
  const archiveActionTokenRef = useRef(0);
  const loadArchivesRef = useRef<(
    mode?: 'reset' | 'more',
    kindOverride?: InterviewArchiveKind,
  ) => Promise<void>>(async () => undefined);

  // 生成中状态完全由后台任务驱动：刷新后从任务接口恢复，不再靠组件内存里的布尔值。
  const generatingPlan = isInterviewPlanJobActive(planJob);
  const generatingJd = isInterviewPlanJobActive(jdJob);
  const activePlanJobId = generatingPlan && planJob ? planJob.id : null;
  const activeJdJobId = generatingJd && jdJob ? jdJob.id : null;
  // 本地模型流式输出预览：只截取尾部 5000 字展示，避免长计划把 DOM 拖重；完整结果仍等 done 后解析。
  // 服务端只保留尾部 24000 字进度缓冲，两者都是“预览窗口”，不是最终结果截断。
  const STREAM_PROGRESS_BUFFER_MAX_CHARS = 24000;
  const STREAM_PREVIEW_MAX_CHARS = 5000;
  const activeProgressText = generatingPlan
    ? (planJob?.progressText ?? '')
    : generatingJd
      ? (jdJob?.progressText ?? '')
      : '';
  const progressPreview = activeProgressText.length > STREAM_PREVIEW_MAX_CHARS
    ? activeProgressText.slice(-STREAM_PREVIEW_MAX_CHARS)
    : activeProgressText;
  const progressPreviewCapped = activeProgressText.length >= STREAM_PROGRESS_BUFFER_MAX_CHARS;

  useEffect(() => {
    const el = streamPreviewRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [activeProgressText]);

  const isFullMode = planMode === 'full';
  const activeFullPreset = FULL_PLAN_PRESETS.find((item) => item.id === fullCategory) ?? null;
  const estimatedCount = useMemo(
    () => (isFullMode ? 0 : estimatePlanQuestionCount(durationMinutes, styles)),
    [durationMinutes, styles, isFullMode],
  );
  const choosePlanMode = (mode: 'standard' | 'full') => {
    setPlanMode(mode);
    if (mode === 'full' && !fullCategory) setFullCategory('custom');
  };
  const chooseFullPreset = (presetId: string) => {
    setPlanMode('full');
    setFullCategory(presetId);
    const preset = FULL_PLAN_PRESETS.find((item) => item.id === presetId);
    if (preset) setRole(preset.role);
  };
  const setPlanDraftContext = useInterviewContextStore((state) => state.setPlanDraft);
  const setPlanContext = useInterviewContextStore((state) => state.setPlanContext);

  useEffect(() => {
    if (!plan || !Array.isArray(plan.questions) || plan.questions.length === 0) {
      setPlanContext(null);
      return;
    }
    setPlanContext({
      title: plan.title || '',
      company: plan.company || '',
      role: plan.role || '',
      salary: plan.salary || '',
      durationMinutes: Number(plan.durationMinutes) || 0,
      generatedAt: plan.generatedAt || '',
      questions: plan.questions.map((question, index) => ({
        order: Number(question.order) > 0 ? Number(question.order) : index + 1,
        typeLabel: question.typeLabel || question.type || '',
        difficulty: question.difficulty || '',
        minutes: Number(question.minutes) || 0,
        question: question.question || '',
        why: question.why || '',
        assess: Array.isArray(question.assess) ? question.assess.slice(0, 6) : [],
        followUps: Array.isArray(question.followUps) ? question.followUps.slice(0, 6) : [],
        referenceAnswer: question.referenceAnswer || '',
        answerOutline: Array.isArray(question.answerOutline) ? question.answerOutline.slice(0, 6) : [],
        bankQuestionId: question.bankQuestionId || undefined,
      })),
      updatedAt: Date.now(),
    });
    return () => setPlanContext(null);
  }, [plan, setPlanContext]);

  useEffect(() => {
    setPlanDraftContext({
      company: company.trim(),
      role: role.trim(),
      salary: salary.trim(),
      durationMinutes,
      styles: normalizePlanStyles(styles),
      jdExcerpt: jd.trim().slice(0, 1800),
      resumeExcerpt: resume.trim().slice(0, 1800),
      hasPlan: Boolean(plan),
      updatedAt: Date.now(),
    });
    return () => setPlanDraftContext(null);
  }, [company, role, salary, durationMinutes, styles, jd, resume, plan, setPlanDraftContext]);

  useEffect(() => {
    try {
      userScopedStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          company,
          role,
          salary,
          extra,
          jd,
          resume,
          durationMinutes,
          planMode,
          fullCategory,
          styles,
          llmProvider,
          llmModel,
          plan,
          jdMeta,
          planJobId,
          jdJobId,
        } satisfies SavedPlanState),
      );
    } catch {
      // 存储配额满或隐私模式下忽略：不影响本次生成与导出。
    }
  }, [company, role, salary, extra, jd, resume, durationMinutes, planMode, fullCategory, styles, llmProvider, llmModel, plan, jdMeta, planJobId, jdJobId]);

  // 出题模型目录：本地跟随通道配置，外部列出端砚可用模型（含 DeepSeek V4.1 与 Qwen3.8 27B 备选）
  useEffect(() => {
    let cancelled = false;
    fetchAssistantLlmOptions()
      .then((options) => {
        if (!cancelled) setLlmOptions(options);
      })
      .catch(() => {
        // 目录接口失败时仍可用内置推荐按钮与默认模型
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const resolvePlanModel = (provider: InterviewPlanLLMProvider, model: string): string => {
    if (provider === 'auto') return '';
    if (provider === 'local') {
      const localModels = llmOptions?.local.models ?? [];
      if (model && (!llmOptions || localModels.includes(model))) return model;
      return llmOptions?.local.configured_model || localModels[0] || '';
    }
    const externalModels = llmOptions?.external.models ?? [];
    if (model && (!llmOptions || externalModels.includes(model))) return model;
    return llmOptions?.chat_defaults.external || 'deepseek-v4.1-flash-1017';
  };

  const chooseLlmProvider = (provider: InterviewPlanLLMProvider) => {
    setLlmProvider(provider);
    if (provider === 'auto') {
      setLlmModel('');
    } else if (provider === 'local') {
      setLlmModel(llmOptions?.local.configured_model || llmOptions?.local.models[0] || '');
    } else {
      setLlmModel(llmOptions?.chat_defaults.external || 'deepseek-v4.1-flash-1017');
    }
  };

  const chooseInterviewModelPreset = (preset: { provider: 'local' | 'external'; model: string }) => {
    setLlmProvider(preset.provider);
    if (preset.provider === 'local') {
      setLlmModel(llmOptions?.local.configured_model || preset.model || '');
    } else {
      setLlmModel(preset.model);
    }
  };

  const loadHistory = useCallback(async (mode: 'reset' | 'more' = 'reset') => {
    const isMore = mode === 'more';
    const offset = isMore ? historyItemsRef.current.length : 0;
    const token = historyRequestRef.current + 1;
    historyRequestRef.current = token;
    setHistoryError('');
    if (isMore) setHistoryMoreLoading(true);
    else setHistoryLoading(true);
    try {
      const res = await fetchInterviewPlanHistory({
        kind: historyKind === 'all' ? undefined : historyKind,
        status: historyStatus === 'all' ? undefined : historyStatus,
        limit: HISTORY_PAGE_SIZE,
        offset,
      });
      if (token !== historyRequestRef.current) return;
      setHistoryTotal(res.total);
      if (isMore) {
        setHistoryItems((prev) => {
          const seen = new Set(prev.map((item) => item.id));
          const next = [...prev, ...res.items.filter((item) => !seen.has(item.id))];
          historyItemsRef.current = next;
          return next;
        });
      } else {
        historyItemsRef.current = res.items;
        setHistoryItems(res.items);
      }
    } catch (err) {
      if (token !== historyRequestRef.current) return;
      if (isMore) {
        setHistoryError(errText(err, '加载更多历史记录失败，请稍后重试。'));
      } else {
        historyItemsRef.current = [];
        setHistoryItems([]);
        setHistoryTotal(0);
        setHistoryError(errText(err, '加载历史记录失败，请稍后重试。'));
      }
    } finally {
      if (token === historyRequestRef.current) {
        setHistoryLoading(false);
        setHistoryMoreLoading(false);
      }
    }
  }, [historyKind, historyStatus]);

  useEffect(() => {
    loadHistoryRef.current = loadHistory;
  }, [loadHistory]);

  // 筛选条件变化时重新拉第一页；取消上一轮筛选尚未返回的请求结果。
  useEffect(() => {
    setConfirmDeleteId(null);
    void loadHistory('reset');
  }, [loadHistory]);

  const loadArchives = useCallback(async (
    mode: 'reset' | 'more' = 'reset',
    kindOverride?: InterviewArchiveKind,
  ) => {
    const targetKind = kindOverride ?? archiveKind;
    const isMore = mode === 'more';
    const offset = isMore ? archiveItemsRef.current.length : 0;
    const token = archiveRequestRef.current + 1;
    archiveRequestRef.current = token;
    setArchiveError('');
    if (isMore) setArchiveMoreLoading(true);
    else setArchiveLoading(true);
    try {
      const res = await fetchInterviewArchives({
        kind: targetKind,
        limit: ARCHIVE_PAGE_SIZE,
        offset,
      });
      if (token !== archiveRequestRef.current) return;
      setArchiveTotal(res.total);
      if (isMore) {
        setArchiveItems((prev) => {
          const seen = new Set(prev.map((item) => item.id));
          const next = [...prev, ...res.items.filter((item) => !seen.has(item.id))];
          archiveItemsRef.current = next;
          return next;
        });
      } else {
        archiveItemsRef.current = res.items;
        setArchiveItems(res.items);
      }
    } catch (err) {
      if (token !== archiveRequestRef.current) return;
      if (isMore) {
        setArchiveError(errText(err, '加载更多档案失败，请稍后重试。'));
      } else {
        archiveItemsRef.current = [];
        setArchiveItems([]);
        setArchiveTotal(0);
        setArchiveError(errText(err, '加载资料档案失败，请稍后重试。'));
      }
    } finally {
      if (token === archiveRequestRef.current) {
        setArchiveLoading(false);
        setArchiveMoreLoading(false);
      }
    }
  }, [archiveKind]);

  useEffect(() => {
    loadArchivesRef.current = loadArchives;
  }, [loadArchives]);

  useEffect(() => {
    setConfirmArchiveDeleteId(null);
    void loadArchives('reset');
  }, [loadArchives]);

  // 提交成功、轮询完成或失败后刷新历史，让新记录与状态及时出现。
  const planTerminalId =
    planJob && !isInterviewPlanJobActive(planJob) ? planJob.id : '';
  const jdTerminalId =
    jdJob && !isInterviewPlanJobActive(jdJob) ? jdJob.id : '';
  useEffect(() => {
    if (planTerminalId || jdTerminalId) {
      void loadHistoryRef.current('reset');
      // 后台任务成功后会自动归档 JD / 题库，刷新当前档案列表让新档案出现
      void loadArchivesRef.current('reset');
    }
  }, [planTerminalId, jdTerminalId]);

  // 卸载后让历史/日志/详情请求的迟到响应全部失效。
  useEffect(() => () => {
    historyRequestRef.current += 1;
    historyActionTokenRef.current += 1;
    logsRequestRef.current += 1;
    archiveRequestRef.current += 1;
    archiveActionTokenRef.current += 1;
  }, []);

  const expandedLogItem = useMemo(
    () => historyItems.find((item) => item.id === expandedLogId) ?? null,
    [historyItems, expandedLogId],
  );
  const expandedLogActive = expandedLogItem ? isInterviewPlanJobActive(expandedLogItem) : false;

  // 展开日志时立即读取；任务仍在生成中则每 3 秒增量刷新，完成后自动停。
  useEffect(() => {
    if (!expandedLogId) {
      setJobLogs([]);
      setLogsError('');
      setLogsLoading(false);
      return undefined;
    }
    const targetId = expandedLogId;
    let stopped = false;
    let timer: number | undefined;
    let inFlight = false;
    setJobLogs([]);
    setLogsError('');
    const run = async (showLoading: boolean) => {
      if (inFlight) return;
      inFlight = true;
      const token = logsRequestRef.current + 1;
      logsRequestRef.current = token;
      if (showLoading) setLogsLoading(true);
      try {
        const res = await fetchInterviewPlanJobLogs(targetId);
        if (stopped || token !== logsRequestRef.current) return;
        setJobLogs(res.items);
        setLogsError('');
      } catch (err) {
        if (stopped || token !== logsRequestRef.current) return;
        if (showLoading || logsRequestRef.current === token) {
          setLogsError(errText(err, '加载生成日志失败，请稍后重试。'));
        }
      } finally {
        inFlight = false;
        if (!stopped && token === logsRequestRef.current) setLogsLoading(false);
      }
    };
    void run(true);
    if (expandedLogActive) {
      timer = window.setInterval(() => { void run(false); }, HISTORY_LOG_POLL_MS);
    }
    return () => {
      stopped = true;
      if (timer !== undefined) window.clearInterval(timer);
    };
  }, [expandedLogId, expandedLogActive, logsNonce]);

  const applyPlanJob = useCallback((job: InterviewPlanJob<InterviewPlan>) => {
    setPlanJob(job);
    if (job.status === 'done') {
      const result = job.result;
      if (result && Array.isArray(result.questions) && result.questions.length > 0) {
        setPlan(result);
        setError('');
        const channelNote = result.provider
          ? `（${llmProviderLabel(result.provider)}${result.model ? ` · ${result.model}` : ''}）`
          : '';
        setNotice(
          job.cacheHit
            ? `已复用上次生成结果（共 ${result.questions.length} 道题）${channelNote}，未重新调用模型、未消耗 AI 额度。`
            : result.webSearch?.used
              ? `面试计划已生成${channelNote}：联网搜索 MCP 提供了 ${result.sources.length} 条来源，共 ${result.questions.length} 道题。`
              : `面试计划已生成${channelNote}，但本次联网检索未返回来源，请留意核对时效性信息。`,
        );
        window.setTimeout(() => {
          document.getElementById('ip-plan-result')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
        }, 60);
      } else {
        setError('任务已完成，但没有返回有效的面试计划，请重新生成。');
      }
    } else if (job.status === 'failed' || job.status === 'cancelled') {
      setError(job.error || '面试计划生成失败，请稍后重试。');
    }
  }, []);

  const applyJdJob = useCallback((job: InterviewPlanJob<GeneratedInterviewJD>) => {
    setJdJob(job);
    if (job.status === 'done') {
      const result = job.result;
      if (result && typeof result.jd === 'string' && result.jd.trim()) {
        setJd(result.jd);
        setJdMeta(result);
        setError('');
        const count = result.sources?.length ?? 0;
        const channelNote = result.provider
          ? `（${llmProviderLabel(result.provider)}${result.model ? ` · ${result.model}` : ''}）`
          : '';
        setNotice(
          job.cacheHit
            ? '已复用上次生成的 JD，未重新调用模型、未消耗 AI 额度。'
            : result.webSearch?.used
              ? `JD 已生成${channelNote}：先通过 ${result.webSearch.provider || '联网搜索 MCP'} 检索到 ${count} 条岗位资料，再结合资料生成。`
              : `JD 已生成${channelNote}，但联网检索没有返回来源${result.webSearch?.error ? `（${result.webSearch.error}）` : ''}，建议人工核对。`,
        );
      } else {
        setError('任务已完成，但没有返回有效的 JD，请重新生成。');
      }
    } else if (job.status === 'failed' || job.status === 'cancelled') {
      setError(job.error || 'JD 生成失败，请稍后重试。');
    }
  }, []);

  // 页面加载/刷新时按当前登录用户恢复后台任务：进行中就继续轮询，刚完成就补回结果。
  useEffect(() => {
    let cancelled = false;
    const saved = initialRef.current;

    const recoverPlan = async () => {
      try {
        const { job } = await fetchLatestInterviewPlanJob<InterviewPlan>('plan');
        if (cancelled || !job) return;
        if (isInterviewPlanJobActive(job)) {
          setPlanJob(job);
          setPlanJobId(job.id);
          if (job.llmProvider) setLlmProvider(normalizeLLMProvider(job.llmProvider));
          if (job.llmModel !== undefined) setLlmModel(job.llmModel);
          setError('');
          setNotice('');
          return;
        }
        if (job.status === 'done' && job.result) {
          const alreadyShown = job.id === (saved?.planJobId ?? null) && Boolean(saved?.plan);
          if (!alreadyShown) {
            applyPlanJob(job);
            setPlanJobId(job.id);
          }
        } else if (job.status === 'failed' && job.id === (saved?.planJobId ?? null)) {
          setError(job.error || '上次的面试计划生成失败，请重新生成。');
        }
      } catch {
        // 恢复失败不阻塞页面：任务本身仍在后台，重新点生成会命中同一个活跃任务。
      }
    };

    const recoverJd = async () => {
      try {
        const { job } = await fetchLatestInterviewPlanJob<GeneratedInterviewJD>('jd');
        if (cancelled || !job) return;
        if (isInterviewPlanJobActive(job)) {
          setJdJob(job);
          setJdJobId(job.id);
          if (job.llmProvider) setLlmProvider(normalizeLLMProvider(job.llmProvider));
          if (job.llmModel !== undefined) setLlmModel(job.llmModel);
          setError('');
          setNotice('');
          return;
        }
        if (job.status === 'done' && job.result) {
          const alreadyShown = job.id === (saved?.jdJobId ?? null) && Boolean(saved?.jdMeta);
          if (!alreadyShown) {
            applyJdJob(job);
            setJdJobId(job.id);
          }
        } else if (job.status === 'failed' && job.id === (saved?.jdJobId ?? null)) {
          setError(job.error || '上次的 JD 生成失败，请重新生成。');
        }
      } catch {
        // 同上：静默失败，用户可手动重新提交
      }
    };

    void recoverPlan();
    void recoverJd();
    return () => { cancelled = true; };
  }, [applyPlanJob, applyJdJob]);

  // 轮询面试计划任务，直到 done / failed / cancelled。卸载或任务结束即停。
  useEffect(() => {
    if (!activePlanJobId) return undefined;
    let stopped = false;
    let timer: number | undefined;
    let failures = 0;
    const tick = async () => {
      try {
        const job = await fetchInterviewPlanJob<InterviewPlan>(activePlanJobId);
        if (stopped) return;
        failures = 0;
        applyPlanJob(job);
        if (isInterviewPlanJobActive(job)) {
          timer = window.setTimeout(() => { void tick(); }, PLAN_JOB_POLL_MS);
        }
      } catch {
        if (stopped) return;
        failures += 1;
        if (failures >= PLAN_JOB_MAX_POLL_FAILURES) {
          // 任务仍在后台跑；清掉本地生成态让按钮可点，用户再点会命中同一个活跃任务。
          setPlanJob(null);
          setError('查询后台任务进度失败：任务仍会在后台继续，重新点「生成模拟面试计划」或刷新页面即可恢复。');
          return;
        }
        timer = window.setTimeout(() => { void tick(); }, PLAN_JOB_POLL_RETRY_MS);
      }
    };
    void tick();
    return () => {
      stopped = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [activePlanJobId, applyPlanJob]);

  // 轮询 JD 生成任务（同一套后台队列机制）。
  useEffect(() => {
    if (!activeJdJobId) return undefined;
    let stopped = false;
    let timer: number | undefined;
    let failures = 0;
    const tick = async () => {
      try {
        const job = await fetchInterviewPlanJob<GeneratedInterviewJD>(activeJdJobId);
        if (stopped) return;
        failures = 0;
        applyJdJob(job);
        if (isInterviewPlanJobActive(job)) {
          timer = window.setTimeout(() => { void tick(); }, PLAN_JOB_POLL_MS);
        }
      } catch {
        if (stopped) return;
        failures += 1;
        if (failures >= PLAN_JOB_MAX_POLL_FAILURES) {
          setJdJob(null);
          setError('查询后台任务进度失败：任务仍会在后台继续，重新点「AI 生成 JD」或刷新页面即可恢复。');
          return;
        }
        timer = window.setTimeout(() => { void tick(); }, PLAN_JOB_POLL_RETRY_MS);
      }
    };
    void tick();
    return () => {
      stopped = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [activeJdJobId, applyJdJob]);

  const toggleStyle = (key: InterviewPlanStyle) => {
    setStyles((prev) => {
      if (prev.includes(key)) {
        if (prev.length === 1) return prev;
        return prev.filter((item) => item !== key);
      }
      const order = PLAN_STYLE_OPTIONS.map((item) => item.key);
      return [...prev, key].sort((a, b) => order.indexOf(a) - order.indexOf(b));
    });
  };

  const handleGenerateJd = async (providerOverride?: InterviewPlanLLMProvider, modelOverride?: string) => {
    if (role.trim().length < 2) {
      setError('请先填写目标岗位名称（至少 2 个字）。');
      return;
    }
    const providerToUse = normalizeLLMProvider(providerOverride ?? llmProvider);
    const modelToUse = providerToUse === 'auto'
      ? ''
      : resolvePlanModel(providerToUse, modelOverride !== undefined ? modelOverride : llmModel);
    setError('');
    setNotice('');
    try {
      const job = await submitInterviewJDJob({
        company: company.trim(),
        role: role.trim(),
        salary: salary.trim(),
        extra: extra.trim(),
        llmProvider: providerToUse,
        llmModel: modelToUse,
      });
      setJdJobId(job.id);
      if (job.status === 'done') {
        applyJdJob(job);
      } else {
        setJdJob(job);
        if (job.deduped && isInterviewPlanJobActive(job)) {
          const activeProvider = normalizeLLMProvider(job.llmProvider);
          setLlmProvider(activeProvider);
          if (job.llmModel !== undefined) setLlmModel(job.llmModel);
          setNotice(`检测到你有正在生成的 JD 任务（通道：${llmProviderLabel(activeProvider)}），已直接恢复该任务进度（不会重复扣额度）；如需换通道，等它结束后再提交即可。`);
        }
      }
      void loadHistoryRef.current('reset');
    } catch (err) {
      setError(errText(err, 'JD 生成失败，请稍后重试。'));
    }
  };

  const handleGeneratePlan = async (providerOverride?: InterviewPlanLLMProvider, modelOverride?: string) => {
    if (role.trim().length < 2) {
      setError('请先填写目标岗位名称（至少 2 个字）。');
      return;
    }
    if (jd.trim().length < 20) {
      setError('JD 太短：请手动填写，或先点「AI 生成 JD」。');
      return;
    }
    if (resume.trim().length < 20) {
      setError('简历太短：请粘贴、上传简历文件，或点「恢复默认简历模板」。');
      return;
    }
    const providerToUse = normalizeLLMProvider(providerOverride ?? llmProvider);
    const modelToUse = providerToUse === 'auto'
      ? ''
      : resolvePlanModel(providerToUse, modelOverride !== undefined ? modelOverride : llmModel);
    setError('');
    setNotice('');
    try {
      const job = await submitInterviewPlanJob({
        company: company.trim(),
        role: role.trim(),
        salary: salary.trim(),
        jd: jd.trim(),
        resume: resume.trim(),
        durationMinutes,
        styles: normalizePlanStyles(styles),
        llmProvider: providerToUse,
        llmModel: modelToUse,
        planMode,
        fullCategory: planMode === 'full' ? fullCategory : '',
      });
      setPlanJobId(job.id);
      if (job.status === 'done') {
        applyPlanJob(job);
      } else {
        setPlanJob(job);
        if (job.deduped && isInterviewPlanJobActive(job)) {
          const activeProvider = normalizeLLMProvider(job.llmProvider);
          setLlmProvider(activeProvider);
          if (job.llmModel !== undefined) setLlmModel(job.llmModel);
          setNotice(`检测到你有正在生成的面试计划任务（通道：${llmProviderLabel(activeProvider)}），已直接恢复该任务进度（不会重复扣额度）；如需换通道，等它结束后再提交即可。`);
        }
      }
      void loadHistoryRef.current('reset');
    } catch (err) {
      setError(errText(err, '面试计划生成失败，请稍后重试。'));
    }
  };

  // 顶部快捷按钮进入本页时：锁定通道并立刻按当前表单/草稿发起生成。
  const quickHandledNonceRef = useRef<number | null>(null);
  useEffect(() => {
    if (!quickRequest) return;
    if (quickHandledNonceRef.current === quickRequest.nonce) return;
    quickHandledNonceRef.current = quickRequest.nonce;
    const provider = normalizeLLMProvider(quickRequest.provider);
    const quickModel = provider === 'external'
      ? (llmOptions?.chat_defaults.external || 'deepseek-v4.1-flash-1017')
      : resolvePlanModel(provider, llmModel);
    setLlmProvider(provider);
    setLlmModel(quickModel);
    void handleGeneratePlan(provider, quickModel);
    onQuickRequestHandled?.(quickRequest.nonce);
    // 只响应一次新的快捷请求；表单状态从本次渲染闭包读取最新值。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [quickRequest]);

  const historyActionBusy = Boolean(
    historyViewingId || historyReusingId || historyDeletingId,
  );

  const handleViewHistory = async (item: InterviewPlanHistoryItem) => {
    if (historyActionBusy || generatingPlan || generatingJd || !item.hasResult) return;
    const token = historyActionTokenRef.current + 1;
    historyActionTokenRef.current = token;
    setHistoryError('');
    setHistoryViewingId(item.id);
    try {
      const job = await fetchInterviewPlanJob(item.id);
      if (token !== historyActionTokenRef.current) return;
      if (item.kind === 'plan') {
        const detail = job as InterviewPlanJob<InterviewPlan>;
        applyPlanJob(detail);
        setPlanJobId(detail.id);
      } else {
        const detail = job as InterviewPlanJob<GeneratedInterviewJD>;
        applyJdJob(detail);
        setJdJobId(detail.id);
        window.setTimeout(() => {
          document.querySelector('.ip-jd-editor')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
        }, 60);
      }
      setNotice('已载入历史任务的结果，可继续查看或导出。');
    } catch (err) {
      if (token === historyActionTokenRef.current) {
        setHistoryError(errText(err, '加载历史任务详情失败，请稍后重试。'));
      }
    } finally {
      if (token === historyActionTokenRef.current) setHistoryViewingId(null);
    }
  };

  const handleReuseHistory = async (item: InterviewPlanHistoryItem) => {
    if (historyActionBusy || generatingPlan || generatingJd) return;
    const token = historyActionTokenRef.current + 1;
    historyActionTokenRef.current = token;
    setHistoryError('');
    setHistoryReusingId(item.id);
    try {
      const job = await fetchInterviewPlanJob(item.id);
      if (token !== historyActionTokenRef.current) return;
      const payload = job.payload ?? {};
      setCompany(payload.company ?? item.company ?? '');
      setRole(payload.role ?? item.role ?? '');
      setSalary(payload.salary ?? item.salary ?? '');
      setLlmProvider(normalizeLLMProvider(payload.llm_provider ?? item.llmProvider));
      setLlmModel(payload.llm_model ?? item.llmModel ?? '');
      if (typeof payload.extra === 'string') setExtra(payload.extra);
      if (item.kind === 'plan') {
        if (typeof payload.jd === 'string' && payload.jd.trim()) setJd(payload.jd);
        if (typeof payload.resume === 'string' && payload.resume.trim()) setResume(payload.resume);
        const nextDuration = payload.duration_minutes ?? item.durationMinutes;
        if (typeof nextDuration === 'number' && Number.isFinite(nextDuration)) {
          setDurationMinutes(Math.max(20, Math.min(180, Math.round(nextDuration))));
        }
        if (Array.isArray(payload.styles) && payload.styles.length > 0) {
          setStyles(normalizePlanStyles(payload.styles as InterviewPlanStyle[]));
        }
        setPlanMode(payload.plan_mode === 'full' ? 'full' : 'standard');
        setFullCategory(typeof payload.full_category === 'string' && payload.full_category.trim() ? payload.full_category.trim() : 'custom');
        setJdMeta(null);
      }
      setError('');
      setNotice('已载入这条历史任务的参数，可直接修改后重新生成。');
      document.querySelector('.ip-builder')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
    } catch (err) {
      if (token === historyActionTokenRef.current) {
        setHistoryError(errText(err, '读取历史参数失败，请稍后重试。'));
      }
    } finally {
      if (token === historyActionTokenRef.current) setHistoryReusingId(null);
    }
  };

  const handleConfirmDelete = async (item: InterviewPlanHistoryItem) => {
    if (historyActionBusy || isInterviewPlanJobActive(item)) return;
    const token = historyActionTokenRef.current + 1;
    historyActionTokenRef.current = token;
    setHistoryError('');
    setHistoryDeletingId(item.id);
    try {
      await deleteInterviewPlanJob(item.id);
      if (token !== historyActionTokenRef.current) return;
      setHistoryItems((prev) => {
        const next = prev.filter((row) => row.id !== item.id);
        historyItemsRef.current = next;
        return next;
      });
      setHistoryTotal((prev) => Math.max(0, prev - 1));
      setConfirmDeleteId(null);
      if (expandedLogId === item.id) setExpandedLogId(null);
      if (item.kind === 'plan') {
        if (planJob?.id === item.id || planJobId === item.id) setPlan(null);
        setPlanJob((prev) => (prev?.id === item.id ? null : prev));
        setPlanJobId((prev) => (prev === item.id ? null : prev));
      } else {
        if (jdJob?.id === item.id || jdJobId === item.id) setJdMeta(null);
        setJdJob((prev) => (prev?.id === item.id ? null : prev));
        setJdJobId((prev) => (prev === item.id ? null : prev));
      }
      setNotice('已删除这条历史记录，对应日志也已清理。');
    } catch (err) {
      if (token === historyActionTokenRef.current) {
        setHistoryError(errText(err, '删除历史记录失败，请稍后重试。'));
      }
    } finally {
      if (token === historyActionTokenRef.current) setHistoryDeletingId(null);
    }
  };

  const toggleJobLogs = (jobId: string) => {
    if (expandedLogId === jobId) {
      setExpandedLogId(null);
      return;
    }
    setExpandedLogId(jobId);
    setLogsNonce((value) => value + 1);
  };

  const archiveActionBusy = Boolean(
    archiveSaving || archiveViewingId || archiveDeletingId,
  );

  const handleSaveArchive = async (kind: InterviewArchiveKind) => {
    if (archiveActionBusy) return;
    if (kind === 'jd' && jd.trim().length < 20) {
      setArchiveError('JD 内容太短（至少 20 字），无法存档。');
      return;
    }
    if (kind === 'resume' && resume.trim().length < 20) {
      setArchiveError('简历内容太短（至少 20 字），无法存档。');
      return;
    }
    if (kind === 'bank' && (!plan || plan.questions.length === 0)) {
      setArchiveError('当前没有可存档的题库，请先生成或载入一份模拟面试计划。');
      return;
    }
    const token = archiveActionTokenRef.current + 1;
    archiveActionTokenRef.current = token;
    setArchiveError('');
    setArchiveSaving(kind);
    try {
      let saved: InterviewArchiveItem;
      if (kind === 'jd') {
        saved = await saveInterviewArchive({
          kind: 'jd',
          company: company.trim(),
          role: role.trim(),
          salary: salary.trim(),
          jd: jd.trim(),
          extra: extra.trim(),
        });
      } else if (kind === 'resume') {
        saved = await saveInterviewArchive({
          kind: 'resume',
          company: company.trim(),
          role: role.trim(),
          salary: salary.trim(),
          resume: resume.trim(),
          fileName: resumeSourceName.trim(),
        });
      } else {
        saved = await saveInterviewArchive({
          kind: 'bank',
          company: (plan?.company || company).trim(),
          role: (plan?.role || role).trim(),
          salary: (plan?.salary || salary).trim(),
          plan: plan as InterviewPlan,
        });
      }
      if (token !== archiveActionTokenRef.current) return;
      setArchiveKind(kind);
      void loadArchivesRef.current('reset', kind);
      setNotice(
        saved.deduped
          ? `这份${ARCHIVE_KIND_LABELS[kind]}已在档案中，直接复用已有记录（未重复保存）。`
          : `已存入${ARCHIVE_KIND_LABELS[kind]}，可在下方「资料档案」随时载入或删除。`,
      );
    } catch (err) {
      if (token === archiveActionTokenRef.current) {
        setArchiveError(errText(err, `保存${ARCHIVE_KIND_LABELS[kind]}失败，请稍后重试。`));
      }
    } finally {
      if (token === archiveActionTokenRef.current) setArchiveSaving(null);
    }
  };

  const handleLoadArchive = async (item: InterviewArchiveItem) => {
    if (archiveActionBusy) return;
    const token = archiveActionTokenRef.current + 1;
    archiveActionTokenRef.current = token;
    setArchiveError('');
    setArchiveViewingId(item.id);
    try {
      const detail = await fetchInterviewArchive(item.id);
      if (token !== archiveActionTokenRef.current) return;
      const content = detail.content ?? {};
      if (item.kind === 'jd') {
        if (typeof content.jd !== 'string' || !content.jd.trim()) {
          setArchiveError('这份 JD 档案内容不完整，无法载入。');
          return;
        }
        setJd(content.jd);
        setExtra(typeof content.extra === 'string' ? content.extra : '');
        setJdMeta(content.jdMeta ?? null);
        if (detail.company) setCompany(detail.company);
        if (detail.role) setRole(detail.role);
        if (detail.salary) setSalary(detail.salary);
        setError('');
        setNotice('已从 JD 档案载入正文与来源信息，可继续修改或直接生成计划。');
        window.setTimeout(() => {
          document.querySelector('.ip-jd-editor')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
        }, 60);
      } else if (item.kind === 'bank') {
        const archivedPlan = content.plan;
        if (!archivedPlan || !Array.isArray(archivedPlan.questions) || archivedPlan.questions.length === 0) {
          setArchiveError('这份题库档案内容不完整，无法查看。');
          return;
        }
        setPlan(archivedPlan);
        if (archivedPlan.company) setCompany(archivedPlan.company);
        if (archivedPlan.role) setRole(archivedPlan.role);
        if (archivedPlan.salary) setSalary(archivedPlan.salary);
        if (typeof archivedPlan.durationMinutes === 'number' && Number.isFinite(archivedPlan.durationMinutes)) {
          setDurationMinutes(Math.max(20, Math.min(180, Math.round(archivedPlan.durationMinutes))));
        }
        setPlanMode(archivedPlan.planMode === 'full' ? 'full' : 'standard');
        setFullCategory(typeof archivedPlan.fullCategory === 'string' && archivedPlan.fullCategory.trim() ? archivedPlan.fullCategory.trim() : 'custom');
        setError('');
        setNotice(`已载入题库档案「${detail.title}」（${archivedPlan.questions.length} 道题），可查看、导出或重新生成。`);
        window.setTimeout(() => {
          document.getElementById('ip-plan-result')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
        }, 60);
      } else {
        if (typeof content.resume !== 'string' || !content.resume.trim()) {
          setArchiveError('这份简历档案内容不完整，无法载入。');
          return;
        }
        setResume(content.resume);
        setResumeSourceName(typeof content.fileName === 'string' ? content.fileName : '');
        setError('');
        setNotice(`已从简历档案「${detail.title}」载入当前简历，可直接编辑或用于生成计划。`);
        window.setTimeout(() => {
          document.querySelector('.ip-resume-editor')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
        }, 60);
      }
    } catch (err) {
      if (token === archiveActionTokenRef.current) {
        setArchiveError(errText(err, '载入档案失败，请稍后重试。'));
      }
    } finally {
      if (token === archiveActionTokenRef.current) setArchiveViewingId(null);
    }
  };

  const handleConfirmArchiveDelete = async (item: InterviewArchiveItem) => {
    if (archiveActionBusy) return;
    const token = archiveActionTokenRef.current + 1;
    archiveActionTokenRef.current = token;
    setArchiveError('');
    setArchiveDeletingId(item.id);
    try {
      await deleteInterviewArchive(item.id);
      if (token !== archiveActionTokenRef.current) return;
      setArchiveItems((prev) => {
        const next = prev.filter((row) => row.id !== item.id);
        archiveItemsRef.current = next;
        return next;
      });
      setArchiveTotal((prev) => Math.max(0, prev - 1));
      setConfirmArchiveDeleteId(null);
      setNotice(`已删除这份${ARCHIVE_KIND_LABELS[item.kind]}；不会影响当前页面正在编辑的内容。`);
    } catch (err) {
      if (token === archiveActionTokenRef.current) {
        setArchiveError(errText(err, '删除档案失败，请稍后重试。'));
      }
    } finally {
      if (token === archiveActionTokenRef.current) setArchiveDeletingId(null);
    }
  };

  const handleExportMd = () => {
    if (!plan) return;
    downloadTextFile(
      buildPlanFilename(plan, 'md'),
      buildInterviewPlanMarkdown(plan),
      'text/markdown',
    );
  };

  const handleExportHtml = () => {
    if (!plan) return;
    downloadTextFile(
      buildPlanFilename(plan, 'html'),
      buildInterviewPlanHtml(plan, resolveInterviewPlanExportPalette()),
      'text/html',
    );
  };

  const handlePreviewHtml = () => {
    if (!plan) return;
    // 用应用内弹层 iframe 预览，避免 blob 新标签页在部分浏览器被拦截成空白页。
    setPreviewHtml(buildInterviewPlanHtml(plan, resolveInterviewPlanExportPalette()));
  };

  const handleResetExample = () => {
    setJd(DEFAULT_AGENT_JD);
    setJdMeta(null);
    setNotice('已载入 10–20K AI Agent 开发示例 JD。');
    setError('');
  };

  const handleLoadResume = () => {
    setResume(DEFAULT_CANDIDATE_RESUME);
    setNotice(`已恢复默认简历模板（${DEFAULT_RESUME_VERSION_LABEL}），往下滚可看到 P12 项目经历，可直接编辑或再上传自己的文件。`);
    setError('');
  };

  const handleResumeFileChange = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    // 清空 input 的值，保证同一个文件修改后还能再次上传。
    event.target.value = '';
    if (!file) return;
    const lowerName = file.name.toLowerCase();
    if (!['.md', '.markdown', '.txt', '.docx', '.pdf'].some((ext) => lowerName.endsWith(ext))) {
      setError('只支持 .md、.txt、.docx、.pdf 文件；旧版 .doc 请另存为 .docx 或 PDF 后再上传。');
      setNotice('');
      return;
    }
    if (file.size > RESUME_MAX_BYTES) {
      setError('简历文件超过 5MB，请压缩或精简后再上传。');
      setNotice('');
      return;
    }
    setError('');
    setNotice('');
    setParsingResume(true);
    try {
      const result = await parseResumeFile(file);
      setResume(result.text);
      setResumeSourceName(result.fileName);
      const truncated = result.truncated
        ? `；原文件 ${result.originalChars} 字，超出 12000 字的部分已截断`
        : '';
      let archiveNote = '';
      if (result.text.trim().length >= 20) {
        try {
          const saved = await saveInterviewArchive({
            kind: 'resume',
            company: company.trim(),
            role: role.trim(),
            salary: salary.trim(),
            resume: result.text,
            fileName: result.fileName,
          });
          archiveNote = saved.deduped
            ? '；相同内容已在简历档案中'
            : '；已自动存入简历档案';
          void loadArchivesRef.current('reset');
        } catch {
          archiveNote = '；自动存入档案失败，可点「存入简历档案」手动保存';
        }
      }
      setNotice(`已从「${result.fileName}」解析简历（${result.chars} 字${truncated}），可直接在下方修改${archiveNote}。`);
    } catch (err) {
      setError(errText(err, '简历文件解析失败，请换一个文件或直接粘贴简历文字。'));
    } finally {
      setParsingResume(false);
    }
  };

  const activeProviderMode = normalizeLLMProvider(
    generatingPlan ? (planJob?.llmProvider ?? llmProvider) : (jdJob?.llmProvider ?? llmProvider),
  );
  const activeModelName = generatingPlan
    ? (planJob?.llmModel ?? llmModel)
    : (jdJob?.llmModel ?? llmModel);
  const activeProviderLabel = `${llmProviderLabel(activeProviderMode)}${
    activeProviderMode !== 'auto' && activeModelName ? ` · ${activeModelName}` : ''
  }`;
  const interviewModelPresets = llmOptions?.interview_recommended?.length
    ? llmOptions.interview_recommended
    : FALLBACK_INTERVIEW_MODEL_PRESETS;
  const externalCatalog = llmOptions?.external.catalog ?? [];
  const externalModelLabel = (id: string) =>
    externalCatalog.find((item) => item.id === id)?.label ?? id;
  const selectedModelValue = llmProvider === 'auto'
    ? ''
    : llmProvider === 'local'
      ? (llmModel || llmOptions?.local.configured_model || llmOptions?.local.models[0] || '')
      : (llmModel || llmOptions?.chat_defaults.external || 'deepseek-v4.1-flash-1017');
  const rawModelChoices = llmProvider === 'local'
    ? (llmOptions?.local.models ?? [])
    : llmProvider === 'external'
      ? (llmOptions?.external.models ?? [])
      : [];
  const modelChoices = selectedModelValue && !rawModelChoices.includes(selectedModelValue)
    ? [selectedModelValue, ...rawModelChoices]
    : rawModelChoices;
  const loadingSteps = generatingPlan
    ? [
        '① 调用联网搜索 MCP（阿里云百炼 WebSearch）检索岗位资料',
        '② 从本应用个人题库里检索与 JD / 简历最贴合的参考题',
        `③ ${activeProviderLabel} ${isFullMode
          ? '按模块分批生成超全学习版题库（题量由 LLM 根据覆盖情况决定）'
          : `结合 JD、简历、岗位资料与个人题库生成约 ${estimatedCount} 道开放式题`}`,
      ]
    : [
        '① 调用联网搜索 MCP（阿里云百炼 WebSearch）检索岗位职责与技能要求',
        `② ${activeProviderLabel} 结合检索资料生成 Markdown JD`,
      ];
  const activeStage = generatingPlan ? (planJob?.stage ?? 'queued') : (jdJob?.stage ?? 'queued');
  const activeStageStep = generatingPlan
    ? (PLAN_STAGE_STEP[activeStage] ?? 0)
    : (JD_STAGE_STEP[activeStage] ?? 0);
  const activeStageLabel = generatingPlan
    ? activeStage === 'generating'
      ? `③ ${activeProviderLabel} 正在${isFullMode ? '分批' : ''}生成结构化题目（${isFullMode ? '超全学习版可能需要十几分钟' : '长计划可能需要几分钟'}）`
      : (PLAN_STAGE_LABEL[activeStage] ?? activeStage)
    : activeStage === 'generating'
      ? `② ${activeProviderLabel} 正在生成 Markdown JD`
      : (JD_STAGE_LABEL[activeStage] ?? activeStage);
  const activeJobShortId = ((generatingPlan ? planJob?.id : jdJob?.id) ?? '').slice(0, 8);
  const bankRefs = plan?.bankReferences ?? [];
  const bankCited = plan?.bankCitedCount ?? plan?.questions.filter((q) => q.bankQuestionId).length ?? 0;
  const isPlanQuestionFavorite = (question: string): boolean => {
    const key = normalizePlanQuestionFavoriteKey(question);
    return Boolean(key && planQuestionFavorites[key]);
  };
  const togglePlanQuestionFavorite = (question: InterviewPlanQuestion): void => {
    const key = normalizePlanQuestionFavoriteKey(question.question);
    if (!key) return;
    setPlanQuestionFavorites((prev) => {
      const next = { ...prev };
      if (next[key]) {
        delete next[key];
      } else {
        next[key] = {
          preview: question.question.slice(0, 160),
          company: plan?.company || undefined,
          role: plan?.role || undefined,
          starredAt: new Date().toISOString(),
        };
      }
      writePlanQuestionFavorites(next);
      return next;
    });
  };
  const starredQuestionCount = plan
    ? plan.questions.filter((q) => isPlanQuestionFavorite(q.question)).length
    : 0;
  const visiblePlanQuestions = plan
    ? (starredOnly
        ? plan.questions.filter((q) => isPlanQuestionFavorite(q.question))
        : plan.questions)
    : [];

  const buildBankQuestionPayload = (q: InterviewPlanQuestion) => ({
    question: q.question,
    title: q.question.slice(0, 120),
    type: q.type,
    difficulty: q.difficulty,
    referenceAnswer: q.referenceAnswer || q.answerOutline.join('；'),
    answerOutline: q.answerOutline,
    assess: q.assess,
    followUps: q.followUps,
    tags: [plan?.company, plan?.role].filter((item): item is string => Boolean(item)),
    why: q.why,
    company: plan?.company || '',
    role: plan?.role || '',
    planTitle: plan?.title || '',
    sourceJobId: planJobId || '',
  });

  const addPlanQuestionToBank = async (q: InterviewPlanQuestion): Promise<void> => {
    const key = normalizePlanQuestionFavoriteKey(q.question);
    if (!key || planQuestionAdds[key] || addingQuestionKey || addingAllToBank) return;
    setAddingQuestionKey(key);
    try {
      const result = await addInterviewQuestion(buildBankQuestionPayload(q));
      const record = {
        questionId: result.item.id,
        preview: q.question.slice(0, 160),
        addedAt: new Date().toISOString(),
        company: plan?.company || undefined,
        role: plan?.role || undefined,
      };
      setPlanQuestionAdds((prev) => {
        const next = { ...prev, [key]: record };
        writePlanQuestionBankAdds(next);
        return next;
      });
      setNotice(
        result.created
          ? `已加入题库新题区（${result.item.id}），可在「题库」页的「新题收藏」分组查看。`
          : `题库中已有这道题（${result.item.id}），没有重复添加。`,
      );
    } catch (err) {
      setNotice(err instanceof Error ? `加入题库失败：${err.message}` : '加入题库失败，请稍后再试。');
    } finally {
      setAddingQuestionKey('');
    }
  };

  const addAllPlanQuestionsToBank = async (): Promise<void> => {
    if (!plan || addingAllToBank || addingQuestionKey) return;
    setAddingAllToBank(true);
    const nextMap = { ...planQuestionAdds };
    let created = 0;
    let existing = 0;
    let failed = 0;
    try {
      for (const q of plan.questions) {
        const key = normalizePlanQuestionFavoriteKey(q.question);
        if (!key || nextMap[key]) continue;
        try {
          const result = await addInterviewQuestion(buildBankQuestionPayload(q));
          nextMap[key] = {
            questionId: result.item.id,
            preview: q.question.slice(0, 160),
            addedAt: new Date().toISOString(),
            company: plan.company || undefined,
            role: plan.role || undefined,
          };
          if (result.created) created += 1;
          else existing += 1;
        } catch {
          failed += 1;
        }
      }
      setPlanQuestionAdds(nextMap);
      writePlanQuestionBankAdds(nextMap);
      if (failed > 0) {
        setNotice(`已处理本计划题目：新增 ${created} 道，题库已有 ${existing} 道，${failed} 道失败（可稍后单题重试）。`);
      } else if (created + existing === 0) {
        setNotice('本计划的题目都已经在题库里了。');
      } else {
        setNotice(`已处理本计划题目：新增 ${created} 道，题库已有 ${existing} 道。`);
      }
    } finally {
      setAddingAllToBank(false);
    }
  };

  return (
    <div className="ip-page">
      <section className="ip-builder" aria-label="模拟面试计划配置">
        <header className="ip-builder-head">
          <div>
            <span className="ip-eyebrow">AI MOCK INTERVIEW PLANNER</span>
            <h2>按目标岗位，排一套能直接照着面的计划</h2>
            <p>
              填目标公司/团队/地址、岗位（可写多岗位融合或不同改写称呼）和薪资（K / 万 / 年薪 / ×薪 / 面议等写法都支持），
              可让 AI 先联网检索再生成 JD，也可以直接用你自己的 JD 与简历。
              生成计划时会同步检索本应用「我的题库」里的高匹配题作为参考，题目数量按面试时长和风格自动收敛，
              只出问答题 / 场景题 / 项目追问 / 手写题，不出选择题。
            </p>
          </div>
          <div className="ip-count-preview">
            <span>{isFullMode ? '超全学习版' : '预计题数'}</span>
            <strong>{isFullMode ? '不限' : estimatedCount}</strong>
            <em>
              {isFullMode
                ? `LLM 决定题数 · ${styles.length} 种风格`
                : `${durationMinutes} 分钟 · ${styles.length} 种风格`}
            </em>
          </div>
        </header>

        <div className="ip-form-grid ip-form-grid-3">
          <label className="ip-field">
            <span><Building2 size={13} /> 目标公司 / 团队 / 地址</span>
            <input
              value={company}
              onChange={(event) => setCompany(event.target.value)}
              placeholder="例如：深圳南山 · 某 AI 应用团队 · AI 平台组（可留空）"
              maxLength={80}
            />
            <small className="ip-field-hint">
              公司、团队、办公地址或城市写在一起即可（可只填城市）；会用于 JD 地点与通勤/驻场判断，缺失时 AI 不编造。
            </small>
          </label>
          <label className="ip-field">
            <span><Briefcase size={13} /> 岗位名称 / 融合方向</span>
            <input
              value={role}
              onChange={(event) => setRole(event.target.value)}
              placeholder="例如：AI Agent 开发工程师，或「AI应用开发或者FDE」"
              maxLength={80}
            />
            <small className="ip-field-hint">
              支持多岗位融合（A 或 B、A/B、主岗+兼岗）和常见改写/缩写（如 FDE、LLM 应用开发、Agent 开发）；AI 会先判断主岗、兼岗与同义改写，再生成 JD 和题。
            </small>
          </label>
          <label className="ip-field">
            <span><Wallet size={13} /> 薪资范围 / 写法不限</span>
            <input
              value={salary}
              onChange={(event) => setSalary(event.target.value)}
              placeholder="例如：10-20K、23-50K·14薪、2.3-5万/月、年薪30-60万"
              maxLength={40}
            />
            <small className="ip-field-hint">
              支持月薪/年薪/日薪/时薪、K/万/W、13–16 薪、以上/起/面议；保留你的原文口径，并折算月薪校准岗位级别。
            </small>
          </label>
        </div>

        <div className="ip-jd-editor">
          <div className="ip-block-head">
            <div>
              <h3><FileText size={15} /> 岗位 JD</h3>
              <p>先 AI 生成（内部第一阶段调用联网搜索 MCP），或手动粘贴 / 修改。</p>
            </div>
            <div className="ip-inline-actions">
              <button
                type="button"
                className="ip-btn ip-btn-ghost"
                onClick={() => { void handleSaveArchive('jd'); }}
                disabled={
                  archiveActionBusy || generatingPlan || generatingJd || jd.trim().length < 20
                }
                title={jd.trim().length < 20 ? 'JD 至少 20 字才能存档' : '把当前 JD 存入资料档案'}
              >
                {archiveSaving === 'jd'
                  ? <RefreshCw size={14} className="ip-spin" />
                  : <BookMarked size={14} />}
                {archiveSaving === 'jd' ? '保存中…' : '存入 JD 档案'}
              </button>
              <button
                type="button"
                className="ip-btn ip-btn-ghost"
                onClick={handleResetExample}
                disabled={generatingPlan || generatingJd}
              >
                <ClipboardList size={14} /> 载入 10–20K 示例 JD
              </button>
              <button
                type="button"
                className="ip-btn ip-btn-ai"
                onClick={() => { void handleGenerateJd(); }}
                disabled={generatingJd || generatingPlan}
              >
                {generatingJd ? <RefreshCw size={14} className="ip-spin" /> : <Sparkles size={14} />}
                {generatingJd ? '联网检索并生成 JD…' : 'AI 生成 JD'}
              </button>
            </div>
          </div>
          <label className="ip-field ip-field-extra">
            <span>JD 补充要求（可选，仅 AI 生成 JD 时使用）</span>
            <input
              value={extra}
              onChange={(event) => setExtra(event.target.value)}
              placeholder="例如：偏工程落地、需要写 Python、可接受应届有项目作品"
              maxLength={500}
            />
          </label>
          <textarea
            className="ip-textarea ip-textarea-jd"
            value={jd}
            onChange={(event) => setJd(event.target.value)}
            rows={11}
            maxLength={8000}
            placeholder="粘贴目标岗位的 JD，或点右上角「AI 生成 JD」…"
          />
          <div className="ip-textarea-foot">
            <span>{jd.length} / 8000 字符</span>
            {jdMeta?.webSearch && (
              <span className={`ip-inline-status ${jdMeta.webSearch.used ? 'is-ok' : 'is-warn'}`}>
                <Globe size={12} />
                {jdMeta.webSearch.used
                  ? `联网检索已使用 · ${jdMeta.webSearch.sourceCount} 条来源 · ${llmProviderLabel(jdMeta.provider)}${jdMeta.model ? ` ${jdMeta.model}` : ''}`
                  : 'JD 生成时联网检索未返回来源'}
              </span>
            )}
          </div>
          {jdMeta && jdMeta.sources.length > 0 && (
            <details className="ip-jd-sources">
              <summary>查看生成 JD 时的联网来源（{jdMeta.sources.length}）</summary>
              <ol>
                {jdMeta.sources.map((source) => (
                  <li key={source.url}>
                    <a href={source.url} target="_blank" rel="noopener noreferrer">{source.title}</a>
                    <em>{source.hostname}</em>
                  </li>
                ))}
              </ol>
            </details>
          )}
        </div>

        <div className="ip-resume-editor">
          <div className="ip-block-head">
            <div>
              <h3><ListChecks size={15} /> 我的简历</h3>
              <p>支持上传 .md / .txt / .docx / .pdf；越具体，项目追问越贴近你的真实实现，简历里没证据的点会被列为风险。</p>
            </div>
            <div className="ip-inline-actions">
              <input
                ref={resumeFileRef}
                type="file"
                className="ip-file-input"
                accept={RESUME_ACCEPT}
                onChange={(event) => { void handleResumeFileChange(event); }}
                aria-label="上传简历文件"
              />
              <button
                type="button"
                className="ip-btn ip-btn-ghost"
                onClick={() => { void handleSaveArchive('resume'); }}
                disabled={archiveActionBusy || resume.trim().length < 20}
                title={resume.trim().length < 20 ? '简历至少 20 字才能存档' : '把当前简历存入资料档案'}
              >
                {archiveSaving === 'resume'
                  ? <RefreshCw size={14} className="ip-spin" />
                  : <BookMarked size={14} />}
                {archiveSaving === 'resume' ? '保存中…' : '存入简历档案'}
              </button>
              <button
                type="button"
                className="ip-btn ip-btn-ghost"
                onClick={() => resumeFileRef.current?.click()}
                disabled={generatingPlan || generatingJd || parsingResume}
              >
                {parsingResume ? <RefreshCw size={14} className="ip-spin" /> : <Upload size={14} />}
                {parsingResume ? '正在解析简历…' : '上传简历文件'}
              </button>
              <button
                type="button"
                className="ip-btn ip-btn-ghost"
                onClick={handleLoadResume}
                disabled={generatingPlan || generatingJd || parsingResume}
              >
                <ClipboardList size={14} /> 恢复默认简历模板
              </button>
            </div>
          </div>
          <textarea
            className="ip-textarea ip-textarea-resume"
            value={resume}
            onChange={(event) => setResume(event.target.value)}
            rows={10}
            maxLength={12000}
            placeholder="粘贴你的简历（项目经历、技术栈、指标与职责）…"
          />
          <div className="ip-textarea-foot">
            <span>{resume.length} / 12000 字符</span>
            {resume.trim() === DEFAULT_CANDIDATE_RESUME.trim() ? (
              <span className="ip-inline-status is-ok">
                <ListChecks size={12} />
                {DEFAULT_RESUME_VERSION_LABEL}
              </span>
            ) : (
              <span className="ip-inline-status">
                当前为自定义 / 上传简历；想换回内置模板可点「恢复默认简历模板」
              </span>
            )}
          </div>
        </div>

        <div className={`ip-mode-block ${isFullMode ? 'is-full' : ''}`}>
          <div className="ip-option-head">
            <h3><Layers size={15} /> 出题版本</h3>
            <span>
              {isFullMode
                ? 'LLM 决定题数，不限制题数，按学习材料分段生成'
                : '按时长自动估算题数（最多 20 题）'}
            </span>
          </div>
          <div className="ip-mode-switch" role="radiogroup" aria-label="选择出题版本">
            <button
              type="button"
              role="radio"
              aria-checked={!isFullMode}
              className={`ip-mode-option ${!isFullMode ? 'is-active' : ''}`}
              onClick={() => choosePlanMode('standard')}
              disabled={generatingPlan || generatingJd}
            >
              <strong>标准模拟面试</strong>
              <em>按面试时长收敛题数，适合考前模拟与限时训练</em>
            </button>
            <button
              type="button"
              role="radio"
              aria-checked={isFullMode}
              className={`ip-mode-option ${isFullMode ? 'is-active' : ''}`}
              onClick={() => choosePlanMode('full')}
              disabled={generatingPlan || generatingJd}
            >
              <strong>超全学习版 <span className="ip-mode-badge">LLM 决定题数</span></strong>
              <em>不限制题数，分段覆盖完整知识面，适合长期学习材料</em>
            </button>
          </div>
          {isFullMode && (
            <div className="ip-full-presets">
              <div className="ip-full-presets-head">
                <span>完整版备选</span>
                <em>四类已内置完整题库，直接点「打开内置题库」学习；其他岗位或自定义 JD 可在下方贴 JD 后分段生成</em>
              </div>
              <div className="ip-full-preset-grid" role="group" aria-label="完整版备选类型">
                {FULL_PLAN_PRESETS.map((preset) => {
                  const active = fullCategory === preset.id;
                  return (
                    <div key={preset.id} className={`ip-full-preset-card ${active ? 'is-active' : ''}`}>
                      <button
                        type="button"
                        aria-pressed={active}
                        className="ip-full-preset-pick"
                        onClick={() => chooseFullPreset(preset.id)}
                        disabled={generatingPlan || generatingJd}
                      >
                        <strong>{preset.label}</strong>
                        <em>{preset.desc} · 已内置 {preset.count} 题</em>
                      </button>
                      <button
                        type="button"
                        className="ip-full-preset-open"
                        onClick={() => onOpenFullBank?.(preset.id)}
                        disabled={!onOpenFullBank}
                      >
                        打开内置题库
                      </button>
                    </div>
                  );
                })}
                <div className={`ip-full-preset-card ip-full-preset-custom ${fullCategory === 'custom' ? 'is-active' : ''}`}>
                  <button
                    type="button"
                    aria-pressed={fullCategory === 'custom'}
                    className="ip-full-preset-pick"
                    onClick={() => setFullCategory('custom')}
                    disabled={generatingPlan || generatingJd}
                  >
                    <strong>自定义 JD</strong>
                    <em>其他岗位：把 JD 贴在下面，用 LLM 分段生成超全版</em>
                  </button>
                </div>
              </div>
              <p className="ip-full-preset-hint">
                {activeFullPreset
                  ? `已选择「${activeFullPreset.label}」：建议直接打开内置题库查看 ${activeFullPreset.count} 道学习题；如需按当前 JD 重新生成，也会走超全学习版分段续写。`
                  : '当前为自定义 JD：系统会先出第 1 批框架与题目，再根据 LLM 给出的 nextTopics 自动分批续写到覆盖完成（由 LLM 决定何时停止）。'}
              </p>
            </div>
          )}
        </div>

        <div className="ip-options-grid">
          <div className="ip-option-block">
            <div className="ip-option-head">
              <h3><Clock3 size={15} /> 面试时长</h3>
              <span>
                {isFullMode
                  ? '超全学习版不按时长限制题数'
                  : <>约 <strong>{estimatedCount}</strong> 道题（按每题含追问估算）</>}
              </span>
            </div>
            <div className={`ip-duration-row ${isFullMode ? 'is-disabled' : ''}`}>
              {DURATION_OPTIONS.map((minutes) => (
                <button
                  key={minutes}
                  type="button"
                  className={`ip-duration-pill ${durationMinutes === minutes ? 'is-active' : ''}`}
                  onClick={() => setDurationMinutes(minutes)}
                  disabled={generatingPlan || generatingJd || isFullMode}
                >
                  {minutes} 分钟
                </button>
              ))}
              <label className="ip-duration-custom">
                <input
                  type="number"
                  min={20}
                  max={180}
                  step={5}
                  value={durationMinutes}
                  onChange={(event) => {
                    const next = Number(event.target.value);
                    if (!Number.isFinite(next)) return;
                    setDurationMinutes(Math.max(20, Math.min(180, Math.round(next))));
                  }}
                  disabled={generatingPlan || generatingJd || isFullMode}
                  aria-label="自定义面试时长（分钟）"
                />
                <span>分钟</span>
              </label>
            </div>
          </div>

          <div className="ip-option-block">
            <div className="ip-option-head">
              <h3><Target size={15} /> 面试风格</h3>
              <span>可多选，至少保留 1 种</span>
            </div>
            <div className="ip-style-grid">
              {PLAN_STYLE_OPTIONS.map((option) => {
                const active = styles.includes(option.key);
                return (
                  <button
                    key={option.key}
                    type="button"
                    aria-pressed={active}
                    className={`ip-style-btn ${active ? 'is-active' : ''}`}
                    onClick={() => toggleStyle(option.key)}
                    disabled={generatingPlan || generatingJd}
                  >
                    <span className="ip-style-check">{active ? '✓' : ''}</span>
                    <span>
                      <strong>{option.label}</strong>
                      <em>{option.hint}</em>
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        <div className="ip-submit-bar">
          <div className="ip-submit-copy">
            <div className="ip-provider-picker" role="radiogroup" aria-label="生成模型通道">
              <span className="ip-provider-title"><Cpu size={14} /> 模型通道</span>
              <div className="ip-provider-options">
                {LLM_PROVIDER_OPTIONS.map((option) => {
                  const active = llmProvider === option.value;
                  return (
                    <button
                      key={option.value}
                      type="button"
                      role="radio"
                      aria-checked={active}
                      aria-label={option.label}
                      className={`ip-provider-btn is-${option.value} ${active ? 'is-active' : ''}`}
                      onClick={() => chooseLlmProvider(option.value)}
                      disabled={generatingPlan || generatingJd}
                      title={option.hint}
                    >
                      {option.value === 'auto'
                        ? <RefreshCw size={13} />
                        : option.value === 'external'
                          ? <Cloud size={13} />
                          : <Cpu size={13} />}
                      <span>
                        <strong>{option.label}</strong>
                        <em>{option.hint}</em>
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
            <div className="ip-model-picker">
              <span className="ip-provider-title"><Sparkles size={14} /> 出题模型</span>
              <div className="ip-model-presets" role="group" aria-label="推荐出题模型">
                {interviewModelPresets.map((preset) => {
                  const presetModel = preset.provider === 'local'
                    ? (llmOptions?.local.configured_model || '')
                    : preset.model;
                  const active = llmProvider === preset.provider
                    && (preset.provider === 'local' || selectedModelValue === presetModel);
                  return (
                    <button
                      key={preset.id}
                      type="button"
                      aria-pressed={active}
                      className={`ip-model-chip ${active ? 'is-active' : ''}`}
                      onClick={() => chooseInterviewModelPreset(preset)}
                      disabled={generatingPlan || generatingJd}
                      title={preset.note}
                    >
                      <strong>{preset.label}</strong>
                      <em>{preset.note}</em>
                    </button>
                  );
                })}
              </div>
              {llmProvider !== 'auto' && (
                <label className="ip-model-select-wrap">
                  <span>更多{llmProvider === 'external' ? '外部' : '本地'}模型</span>
                  <select
                    className="ip-model-select"
                    aria-label="选择出题模型"
                    value={selectedModelValue}
                    onChange={(event) => setLlmModel(event.target.value)}
                    disabled={generatingPlan || generatingJd || modelChoices.length <= 1}
                  >
                    {modelChoices.map((id) => (
                      <option key={id} value={id}>
                        {llmProvider === 'external' ? externalModelLabel(id) : id}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
            <div className="ip-flow-hint">
              <Globe size={14} />
              <span>
                生成计划固定三步：<strong>① 联网搜索 MCP 检索最新岗位资料</strong> → <strong>② 检索本应用个人题库参考题</strong> → <strong>③ LLM 结合 JD、简历与题源排题</strong>。
                默认「自动策略」跟随系统双通道设置；选了本地或外部通道就只走该通道，失败不会静默切换。
              </span>
            </div>
          </div>
          <button
            type="button"
            className="ip-btn ip-btn-primary ip-btn-xl"
            onClick={() => { void handleGeneratePlan(); }}
            disabled={generatingPlan || generatingJd || parsingResume}
          >
            {generatingPlan ? <RefreshCw size={15} className="ip-spin" /> : <Sparkles size={15} />}
            {generatingPlan
              ? (isFullMode ? '正在分段生成超全学习版…' : '正在生成面试计划…')
              : isFullMode
                ? `生成超全学习版（${llmProviderLabel(llmProvider)}${llmProvider !== 'auto' && selectedModelValue ? ` · ${llmProvider === 'external' ? externalModelLabel(selectedModelValue) : selectedModelValue}` : ''} · LLM 决定题数）`
                : `生成模拟面试计划（${llmProviderLabel(llmProvider)}${llmProvider !== 'auto' && selectedModelValue ? ` · ${llmProvider === 'external' ? externalModelLabel(selectedModelValue) : selectedModelValue}` : ''} · 约 ${estimatedCount} 题）`}
          </button>
        </div>
      </section>

      <section
        className={`ip-history ip-archives ${archivesOpen ? 'is-open' : 'is-collapsed'}`}
        aria-label="面试资料档案"
      >
        <header className="ip-history-head">
          <div className="ip-history-head-copy">
            <h3>
              <button
                type="button"
                className="ip-history-toggle"
                aria-expanded={archivesOpen}
                onClick={() => setArchivesOpen((value) => !value)}
                title="JD、生成的题库和考生简历分别存档；展开后可载入、查看或删除"
              >
                <ChevronDown size={15} className="ip-history-chevron" />
                <BookMarked size={15} /> 资料档案
                <span className="ip-history-count">共 {archiveTotal} 份</span>
              </button>
            </h3>
            {archivesOpen && (
              <p>
                JD、生成的题库（模拟面试计划）和考生简历分别存档，按当前账号隔离；
                AI 生成成功或上传简历文件会自动归档，也可以手动存入；随时载入表单、查看题库或删除。
              </p>
            )}
          </div>
          {archivesOpen && (
            <button
              type="button"
              className="ip-btn ip-btn-ghost ip-history-refresh"
              onClick={() => { void loadArchivesRef.current('reset'); }}
              disabled={archiveLoading}
            >
              <RefreshCw size={13} className={archiveLoading ? 'ip-spin' : ''} /> 刷新
            </button>
          )}
        </header>

        {archivesOpen && (
          <>
        <div className="ip-history-filters">
          <div className="ip-history-tabs" role="group" aria-label="切换资料档案类型">
            {(['jd', 'bank', 'resume'] as const).map((kind) => (
              <button
                key={kind}
                type="button"
                className={`ip-history-tab ${archiveKind === kind ? 'is-active' : ''}`}
                aria-pressed={archiveKind === kind}
                onClick={() => setArchiveKind(kind)}
              >
                {ARCHIVE_KIND_LABELS[kind]}
              </button>
            ))}
          </div>
          <span className="ip-archive-count">
            当前 {ARCHIVE_KIND_LABELS[archiveKind]} · 共 {archiveTotal} 份
          </span>
        </div>

        {archiveError && (
          <div className="ip-history-error" role="alert">
            <AlertTriangle size={14} />
            <span>{archiveError}</span>
            <button
              type="button"
              aria-label="关闭档案错误提示"
              onClick={() => setArchiveError('')}
            >
              <X size={13} />
            </button>
          </div>
        )}

        {archiveLoading && archiveItems.length === 0 ? (
          <p className="ip-history-empty">正在加载资料档案…</p>
        ) : archiveItems.length === 0 ? (
          <p className="ip-history-empty">{ARCHIVE_EMPTY_HINT[archiveKind]}</p>
        ) : (
          <ul className="ip-history-list">
            {archiveItems.map((item) => {
              const confirming = confirmArchiveDeleteId === item.id;
              const viewing = archiveViewingId === item.id;
              const deleting = archiveDeletingId === item.id;
              const actionLabel = item.kind === 'jd'
                ? '载入 JD'
                : item.kind === 'bank'
                  ? '查看题库'
                  : '载入简历';
              return (
                <li key={item.id} className="ip-history-item">
                  <div className="ip-history-row">
                    <div className="ip-history-main">
                      <div className="ip-history-tags">
                        <span className={`ip-history-kind is-${item.kind}`}>
                          {ARCHIVE_KIND_LABELS[item.kind]}
                        </span>
                        <span className={`ip-archive-source ${item.sourceJobId ? 'is-auto' : ''}`}>
                          {item.sourceJobId ? '生成自动归档' : '手动保存'}
                        </span>
                        <span className="ip-history-time">{formatHistoryTime(item.createdAt)}</span>
                      </div>
                      <strong className="ip-history-title">
                        {item.title || `${item.company || '未指定公司'} · ${item.role || '未填写岗位'}`}
                      </strong>
                      <p className="ip-history-sub">
                        {item.company || '未指定公司'} · {item.role || '未填写岗位'}
                        {item.salary ? ` · ${item.salary}` : ''}
                        {item.kind === 'bank' && item.questionCount > 0
                          ? ` · ${item.questionCount} 题`
                          : ''}
                      </p>
                      {item.summary && (
                        <p className="ip-archive-summary">{item.summary}</p>
                      )}
                    </div>
                    <div className="ip-history-actions">
                      <button
                        type="button"
                        className="ip-btn ip-btn-ghost ip-btn-sm"
                        onClick={() => { void handleLoadArchive(item); }}
                        disabled={archiveActionBusy}
                      >
                        {viewing
                          ? <RefreshCw size={13} className="ip-spin" />
                          : item.kind === 'bank'
                            ? <Eye size={13} />
                            : <RotateCcw size={13} />}
                        {viewing ? '载入中…' : actionLabel}
                      </button>
                      <button
                        type="button"
                        className="ip-btn ip-btn-ghost ip-btn-sm ip-history-delete-btn"
                        onClick={() => setConfirmArchiveDeleteId(item.id)}
                        disabled={archiveActionBusy}
                      >
                        {deleting
                          ? <RefreshCw size={13} className="ip-spin" />
                          : <Trash2 size={13} />}
                        删除
                      </button>
                    </div>
                  </div>

                  {confirming && (
                    <div
                      className="ip-history-confirm"
                      role="group"
                      aria-label="确认删除资料档案"
                    >
                      <AlertTriangle size={14} />
                      <span>删除后不可恢复；不会影响生成历史与当前页面正在编辑的内容。</span>
                      <button
                        type="button"
                        className="ip-btn ip-btn-danger ip-btn-sm"
                        onClick={() => { void handleConfirmArchiveDelete(item); }}
                        disabled={deleting}
                      >
                        {deleting ? '删除中…' : '确认删除'}
                      </button>
                      <button
                        type="button"
                        className="ip-btn ip-btn-ghost ip-btn-sm"
                        onClick={() => setConfirmArchiveDeleteId(null)}
                        disabled={deleting}
                      >
                        取消
                      </button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {(archiveItems.length > 0 || archiveTotal > 0) && (
          <footer className="ip-history-foot">
            <span>
              总计 {archiveTotal} 份
              {archiveItems.length < archiveTotal ? `，已显示 ${archiveItems.length} 份` : ''}
            </span>
            {archiveItems.length < archiveTotal && (
              <button
                type="button"
                className="ip-btn ip-btn-ghost ip-btn-sm"
                onClick={() => { void loadArchivesRef.current('more'); }}
                disabled={archiveMoreLoading || archiveLoading}
              >
                {archiveMoreLoading
                  ? <RefreshCw size={13} className="ip-spin" />
                  : <ChevronDown size={13} />}
                {archiveMoreLoading ? '加载中…' : '加载更多'}
              </button>
            )}
          </footer>
        )}
          </>
        )}
      </section>

      <section
        className={`ip-history ${historyOpen ? 'is-open' : 'is-collapsed'}`}
        aria-label="生成历史记录"
      >
        <header className="ip-history-head">
          <div className="ip-history-head-copy">
            <h3>
              <button
                type="button"
                className="ip-history-toggle"
                aria-expanded={historyOpen}
                onClick={() => setHistoryOpen((value) => !value)}
                title="查看每次生成的面试计划与 JD 历史；展开后可筛选、查看结果、复用参数或删除"
              >
                <ChevronDown size={15} className="ip-history-chevron" />
                <History size={15} /> 生成历史
                <span className="ip-history-count">共 {historyTotal} 条</span>
              </button>
            </h3>
            {historyOpen && (
              <p>
                每次生成的面试计划与 JD 都会保留在这里，可查看结果、复用参数或删除；
                生成日志会记录提交、阶段切换、重试、失败与完成。
              </p>
            )}
          </div>
          {historyOpen && (
            <button
              type="button"
              className="ip-btn ip-btn-ghost ip-history-refresh"
              onClick={() => { void loadHistoryRef.current('reset'); }}
              disabled={historyLoading}
            >
              <RefreshCw size={13} className={historyLoading ? 'ip-spin' : ''} /> 刷新
            </button>
          )}
        </header>

        {historyOpen && (
          <>
        <div className="ip-history-filters">
          <div className="ip-history-tabs" role="group" aria-label="按类型筛选历史记录">
            {(['all', 'plan', 'jd'] as const).map((key) => (
              <button
                key={key}
                type="button"
                className={`ip-history-tab ${historyKind === key ? 'is-active' : ''}`}
                aria-pressed={historyKind === key}
                onClick={() => setHistoryKind(key)}
              >
                {HISTORY_KIND_LABELS[key]}
              </button>
            ))}
          </div>
          <select
            className="ip-history-status-select"
            aria-label="按状态筛选历史记录"
            value={historyStatus}
            onChange={(event) => setHistoryStatus(event.target.value as 'all' | InterviewPlanJobStatus)}
          >
            {HISTORY_STATUS_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </div>

        {historyError && (
          <div className="ip-history-error" role="alert">
            <AlertTriangle size={14} />
            <span>{historyError}</span>
            <button type="button" aria-label="关闭历史记录错误提示" onClick={() => setHistoryError('')}>
              <X size={13} />
            </button>
          </div>
        )}

        {historyLoading && historyItems.length === 0 && (
          <p className="ip-history-empty">正在加载历史记录…</p>
        )}
        {!historyLoading && !historyError && historyItems.length === 0 && (
          <p className="ip-history-empty">
            还没有生成记录。提交一次面试计划或 JD 后，会出现在这里。
          </p>
        )}

        {historyItems.length > 0 && (
          <ul className="ip-history-list">
            {historyItems.map((item) => {
              const itemActive = isInterviewPlanJobActive(item);
              const actionBusy = historyActionBusy || generatingPlan || generatingJd;
              const logsOpen = expandedLogId === item.id;
              const viewDisabled = itemActive || actionBusy || !item.hasResult;
              const reuseDisabled = actionBusy;
              const deleteDisabled = itemActive || historyActionBusy;
              return (
                <li
                  key={item.id}
                  className={`ip-history-item is-${item.status} ${logsOpen ? 'is-expanded' : ''}`}
                >
                  <div className="ip-history-row">
                    <div className="ip-history-main">
                      <div className="ip-history-tags">
                        <span className={`ip-history-kind is-${item.kind}`}>
                          {HISTORY_KIND_LABELS[item.kind]}
                        </span>
                        <span className={`ip-history-status is-${item.status}`}>
                          {HISTORY_STATUS_LABELS[item.status] ?? item.status}
                        </span>
                        {(item.provider || (item.llmProvider && item.llmProvider !== 'auto')) && (
                          <span className={`ip-history-provider is-${item.provider || item.llmProvider}`}>
                            {(item.provider || item.llmProvider) === 'external'
                              ? <Cloud size={11} />
                              : <Cpu size={11} />}
                            {llmProviderLabel(item.provider || item.llmProvider)}
                            {item.model ? ` · ${item.model}` : ''}
                          </span>
                        )}
                        <span className="ip-history-time">{formatHistoryTime(item.createdAt)}</span>
                        {item.attempts > 1 && (
                          <span className="ip-history-attempts">尝试 {item.attempts} 次</span>
                        )}
                      </div>
                      <strong className="ip-history-title">
                        {item.title || `${item.company || '未指定公司'} · ${item.role || '未填写岗位'}`}
                      </strong>
                      <p className="ip-history-sub">
                        {item.company || '未指定公司'} · {item.role || '未填写岗位'}
                        {item.kind === 'plan' && item.durationMinutes
                          ? ` · ${item.durationMinutes} 分钟`
                          : ''}
                        {item.kind === 'plan' && item.questionCount > 0
                          ? ` · ${item.questionCount} 题`
                          : ''}
                        {item.salary ? ` · ${item.salary}` : ''}
                      </p>
                      {item.status === 'failed' && item.error && (
                        <p className="ip-history-fail">{item.error}</p>
                      )}
                    </div>
                    <div className="ip-history-actions">
                      {item.hasResult && (
                        <button
                          type="button"
                          className="ip-btn ip-btn-ghost ip-btn-sm"
                          onClick={() => { void handleViewHistory(item); }}
                          disabled={viewDisabled}
                          title={itemActive ? '任务生成完成后才能查看' : undefined}
                        >
                          {historyViewingId === item.id
                            ? <RefreshCw size={13} className="ip-spin" />
                            : <Eye size={13} />}
                          {historyViewingId === item.id ? '载入中…' : '查看'}
                        </button>
                      )}
                      <button
                        type="button"
                        className="ip-btn ip-btn-ghost ip-btn-sm"
                        onClick={() => { void handleReuseHistory(item); }}
                        disabled={reuseDisabled}
                      >
                        {historyReusingId === item.id
                          ? <RefreshCw size={13} className="ip-spin" />
                          : <RotateCcw size={13} />}
                        {historyReusingId === item.id ? '载入中…' : '复用参数'}
                      </button>
                      <button
                        type="button"
                        className="ip-btn ip-btn-ghost ip-btn-sm"
                        aria-expanded={logsOpen}
                        onClick={() => toggleJobLogs(item.id)}
                      >
                        {logsOpen ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                        {logsOpen ? '收起日志' : '日志'}
                      </button>
                      <button
                        type="button"
                        className="ip-btn ip-btn-ghost ip-btn-sm ip-history-delete-btn"
                        onClick={() => setConfirmDeleteId(item.id)}
                        disabled={deleteDisabled}
                        title={itemActive ? '任务生成中，完成或失败后才能删除' : undefined}
                      >
                        {historyDeletingId === item.id
                          ? <RefreshCw size={13} className="ip-spin" />
                          : <Trash2 size={13} />}
                        删除
                      </button>
                    </div>
                  </div>

                  {confirmDeleteId === item.id && (
                    <div className="ip-history-confirm" role="group" aria-label="确认删除历史记录">
                      <AlertTriangle size={14} />
                      <span>删除后不可恢复，这条任务的生成日志也会一并清理。</span>
                      <button
                        type="button"
                        className="ip-btn ip-btn-danger ip-btn-sm"
                        onClick={() => { void handleConfirmDelete(item); }}
                        disabled={historyDeletingId === item.id}
                      >
                        {historyDeletingId === item.id ? '删除中…' : '确认删除'}
                      </button>
                      <button
                        type="button"
                        className="ip-btn ip-btn-ghost ip-btn-sm"
                        onClick={() => setConfirmDeleteId(null)}
                        disabled={historyDeletingId === item.id}
                      >
                        取消
                      </button>
                    </div>
                  )}

                  {logsOpen && (
                    <div className="ip-history-logs" aria-live="polite">
                      <div className="ip-history-logs-head">
                        <span>生成日志 · {item.id.slice(0, 8)}</span>
                        <button
                          type="button"
                          className="ip-btn ip-btn-ghost ip-btn-sm"
                          onClick={() => setLogsNonce((value) => value + 1)}
                          disabled={logsLoading}
                        >
                          <RefreshCw size={12} className={logsLoading ? 'ip-spin' : ''} /> 刷新日志
                        </button>
                      </div>
                      {logsError && <p className="ip-history-error-inline">{logsError}</p>}
                      {logsLoading && jobLogs.length === 0 && (
                        <p className="ip-history-logs-empty">正在读取生成日志…</p>
                      )}
                      {!logsLoading && !logsError && jobLogs.length === 0 && (
                        <p className="ip-history-logs-empty">这个任务暂时没有日志记录。</p>
                      )}
                      {jobLogs.length > 0 && (
                        <ol className="ip-log-list">
                          {jobLogs.map((log) => (
                            <li key={log.id} className={`ip-log-item is-${log.level}`}>
                              <span className="ip-log-dot" aria-hidden="true" />
                              <time dateTime={log.createdAt ?? undefined}>{formatLogTime(log.createdAt)}</time>
                              <span className="ip-log-level">
                                {log.level === 'error' ? '错误' : log.level === 'warning' ? '警告' : '信息'}
                              </span>
                              <span className="ip-log-event">{log.eventLabel}</span>
                              <p>{log.message}</p>
                            </li>
                          ))}
                        </ol>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {(historyItems.length > 0 || historyTotal > 0) && (
          <footer className="ip-history-foot">
            <span>
              总计 {historyTotal} 条
              {historyItems.length < historyTotal ? `，已显示 ${historyItems.length} 条` : ''}
            </span>
            {historyItems.length < historyTotal && (
              <button
                type="button"
                className="ip-btn ip-btn-ghost ip-btn-sm"
                onClick={() => { void loadHistoryRef.current('more'); }}
                disabled={historyMoreLoading || historyLoading}
              >
                {historyMoreLoading
                  ? <RefreshCw size={13} className="ip-spin" />
                  : <ChevronDown size={13} />}
                {historyMoreLoading ? '加载中…' : '加载更多'}
              </button>
            )}
          </footer>
        )}
          </>
        )}
      </section>

      {error && (
        <div className="ip-alert ip-alert-error" role="alert">
          <AlertTriangle size={16} />
          <span>{error}</span>
        </div>
      )}
      {notice && !error && (
        <div className="ip-alert ip-alert-ok" role="status">
          <CheckCircle2 size={16} />
          <span>{notice}</span>
        </div>
      )}

      {(generatingPlan || generatingJd) && (
        <section className="ip-loading" aria-live="polite">
          <div className="ip-loading-orb"><Sparkles size={20} /></div>
          <div>
            <h3>{generatingPlan ? '正在编排你的模拟面试计划' : '正在联网检索并生成 JD'}</h3>
            <ul>
              {loadingSteps.map((step, index) => {
                const state = index < activeStageStep ? 'is-done' : index === activeStageStep ? 'is-active' : '';
                return (
                  <li key={step} className={state}>
                    <span className="ip-step-dot">{index < activeStageStep ? '✓' : index + 1}</span>
                    {step}
                  </li>
                );
              })}
            </ul>
            <p className="ip-loading-queue-note">
              后台队列任务 {activeJobShortId} · {activeStageLabel}。任务由独立 worker 执行，刷新或关闭页面不会丢，回来会自动恢复进度。
            </p>
            {activeProgressText && (
              <div className="ip-stream-preview" data-testid="interview-plan-stream-preview">
                <div className="ip-stream-head">
                  <span>模型实时输出</span>
                  <span>
                    {progressPreviewCapped
                      ? '预览仅保留最近片段'
                      : `已输出 ${activeProgressText.length.toLocaleString()} 字符`}
                  </span>
                </div>
                <pre ref={streamPreviewRef} className="ip-stream-body">{progressPreview}</pre>
                <p className="ip-stream-foot">
                  这里只预览最近 {Math.min(progressPreview.length, STREAM_PREVIEW_MAX_CHARS).toLocaleString()} 字
                  {progressPreviewCapped
                    ? `（服务端最多保留尾部 ${STREAM_PROGRESS_BUFFER_MAX_CHARS.toLocaleString()} 字缓存）`
                    : ''}
                  ，不是结果截断；{isFullMode
                    ? '超全学习版会按批继续生成，完成后解析全部批次并替换为正式计划。'
                    : '完成后会自动解析为结构化题目并替换为正式计划。'}
                </p>
              </div>
            )}
          </div>
        </section>
      )}

      {plan && (
        <section className="ip-plan" id="ip-plan-result" aria-label="模拟面试计划结果">
          <header className="ip-plan-hero">
            <div className="ip-plan-hero-copy">
              <span className="ip-plan-eyebrow">MOCK INTERVIEW PLAN · 模拟面试计划</span>
              <h2>{plan.title}</h2>
              <div className="ip-plan-meta">
                <span><Building2 size={12} /> {plan.company || '未指定公司'}</span>
                <span><Briefcase size={12} /> {plan.role}</span>
                <span><Wallet size={12} /> {plan.salary || '薪资未指定'}</span>
                {plan.planMode === 'full'
                  ? <span><Layers size={12} /> 完整版学习路径</span>
                  : <span><Clock3 size={12} /> {plan.durationMinutes} 分钟</span>}
                <span><ListChecks size={12} /> {plan.questions.length} 道题</span>
                {plan.planMode === 'full' && (
                  <span className="ip-chip-full">
                    <Sparkles size={12} /> 超全学习版{plan.fullCategoryLabel ? ` · ${plan.fullCategoryLabel}` : ''}
                    {plan.fullBatchCount ? ` · ${plan.fullBatchCount} 批分段` : ''}
                  </span>
                )}
                {plan.provider && (
                  <span className="ip-chip-provider">
                    {plan.provider === 'external' ? <Cloud size={12} /> : <Cpu size={12} />}
                    {llmProviderLabel(plan.provider)}
                    {plan.model ? ` · ${plan.model}` : ''}
                  </span>
                )}
                {plan.styleLabels.map((label) => (
                  <span key={label} className="ip-chip-soft">{label}</span>
                ))}
              </div>
              <div className={`ip-web-badge ${plan.webSearch?.used ? 'is-ok' : 'is-warn'}`}>
                <Globe size={13} />
                {plan.webSearch?.used
                  ? `联网搜索 MCP 已使用 · ${plan.webSearch.provider || '阿里云百炼 WebSearch'} · ${plan.sources.length} 条来源`
                  : `联网搜索未返回来源${plan.webSearch?.error ? `：${plan.webSearch.error}` : ''}`}
              </div>
              <div className="ip-bank-badge">
                <BookMarked size={13} />
                本应用个人题库参考 {bankRefs.length} 题 · 已命中/复用 {bankCited} 题
              </div>
            </div>
            <div className="ip-plan-actions">
              <button
                type="button"
                className="ip-btn ip-btn-ghost"
                onClick={() => { void handleSaveArchive('bank'); }}
                disabled={archiveActionBusy}
                title="把当前生成的题库存入资料档案"
              >
                {archiveSaving === 'bank'
                  ? <RefreshCw size={14} className="ip-spin" />
                  : <BookMarked size={14} />}
                {archiveSaving === 'bank' ? '保存中…' : '存入题库档案'}
              </button>
              <button type="button" className="ip-btn ip-btn-ghost" onClick={handlePreviewHtml}>
                <Eye size={14} /> 预览 HTML
              </button>
              <button type="button" className="ip-btn ip-btn-ghost" onClick={handleExportMd}>
                <FileText size={14} /> 导出 MD
              </button>
              <button type="button" className="ip-btn ip-btn-primary" onClick={handleExportHtml}>
                <Download size={14} /> 导出 HTML
              </button>
            </div>
          </header>

          <div className="ip-summary-grid">
            <article className="ip-plan-card">
              <h3><Briefcase size={14} /> 岗位画像</h3>
              <p>{plan.jobSummary || '—'}</p>
            </article>
            <article className="ip-plan-card">
              <h3><Target size={14} /> 候选人画像</h3>
              <p>{plan.candidateSummary || '—'}</p>
            </article>
            <article className="ip-plan-card ip-plan-card-wide">
              <h3><Search size={14} /> 面试策略</h3>
              <p>{plan.strategy || '—'}</p>
            </article>
          </div>

          <div className="ip-two-col">
            <article className="ip-plan-card">
              <h3><Target size={14} /> 能力权重</h3>
              <div className="ip-weight-list">
                {plan.competencyWeights.map((item) => (
                  <div key={item.name} className="ip-weight-row">
                    <div className="ip-weight-top">
                      <strong>{item.name}</strong>
                      <span>{item.weight}%</span>
                    </div>
                    <div className="ip-weight-bar">
                      <i style={{ width: `${Math.max(0, Math.min(100, item.weight))}%` }} />
                    </div>
                    {item.reason && <p>{item.reason}</p>}
                  </div>
                ))}
              </div>
            </article>

            <article className="ip-plan-card">
              <h3>
                <Clock3 size={14} />{' '}
                {plan.planMode === 'full'
                  ? `完整版学习路径（${plan.questions.length} 题 · 不限制总时长）`
                  : `面试节奏（${plan.durationMinutes} 分钟）`}
              </h3>
              <ol className="ip-timeline">
                {plan.timeline.map((item) => (
                  <li key={`${item.phase}-${item.minutes}`}>
                    <span className="ip-timeline-dot" />
                    <div>
                      <strong>{item.phase}</strong>
                      <em>{item.minutes} 分钟 · {item.questionCount} 题</em>
                      <p>{item.goal}</p>
                    </div>
                  </li>
                ))}
              </ol>
            </article>
          </div>

          <div className="ip-question-section">
            <div className="ip-section-title">
              <h3>
                <MessageSquare size={16} /> 面试题（{plan.questions.length} 道）
                {starredQuestionCount > 0 && (
                  <span className="ip-question-star-count">★ 已收藏 {starredQuestionCount}</span>
                )}
              </h3>
              <div className="ip-question-section-tools">
                {starredQuestionCount > 0 && (
                  <button
                    type="button"
                    className={`ip-star-filter ${starredOnly ? 'is-active' : ''}`}
                    aria-pressed={starredOnly}
                    onClick={() => setStarredOnly((value) => !value)}
                  >
                    <Star size={13} fill={starredOnly ? 'currentColor' : 'none'} />
                    {starredOnly ? '查看全部题目' : '只看收藏题'}
                  </button>
                )}
                <button
                  type="button"
                  className="ip-bank-all-btn"
                  disabled={addingAllToBank || Boolean(addingQuestionKey)}
                  onClick={() => void addAllPlanQuestionsToBank()}
                  title="把本计划中尚未加入题库的题目逐题写入题库新题区（题干相同会幂等去重）"
                >
                  <BookMarked size={13} />
                  {addingAllToBank ? '正在加入题库…' : '全部加入题库'}
                </button>
                <span>全部为开放式问答 / 场景 / 项目追问 / 手写题，不含选择题</span>
              </div>
            </div>
            {starredOnly && visiblePlanQuestions.length === 0 ? (
              <p className="ip-favorite-empty">
                当前计划里还没有收藏题，点题目右上角的星标即可收藏。
              </p>
            ) : (
            <div className="ip-question-list">
              {visiblePlanQuestions.map((q) => {
                const favorite = isPlanQuestionFavorite(q.question);
                const questionKey = normalizePlanQuestionFavoriteKey(q.question);
                const bankAdd = planQuestionAdds[questionKey];
                const addingThis = Boolean(questionKey && addingQuestionKey === questionKey);
                return (
                <article
                  key={`${q.order}-${q.question.slice(0, 24)}`}
                  className={`ip-question-card ${favorite ? 'is-starred' : ''}`}
                >
                  <div className="ip-question-head">
                    <span className="ip-question-num">{q.order}</span>
                    <div className="ip-question-tags">
                      <span className={`ip-tag ${typeTone(q.type)}`}>{q.typeLabel}</span>
                      <span className="ip-tag ip-tag-diff">{q.difficulty}</span>
                      <span className="ip-tag ip-tag-time">约 {q.minutes} 分钟</span>
                      {q.bankQuestionId && (
                        <span className="ip-tag ip-tag-bank">我的题库 · {q.bankQuestionId}</span>
                      )}
                      {bankAdd && (
                        <span className="ip-tag ip-tag-added" title={`已加入题库：${bankAdd.questionId}`}>
                          新题收藏 · {bankAdd.questionId}
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      className={`ip-q-bank-btn ${bankAdd ? 'is-on' : ''}`}
                      disabled={Boolean(bankAdd) || addingThis || addingAllToBank}
                      aria-label={bankAdd ? `第 ${q.order} 题已在题库` : `把第 ${q.order} 题加入题库`}
                      title={bankAdd ? `已在题库新题区（${bankAdd.questionId}）` : '加入题库新题区，之后可在题库页搜索、收藏和模拟练习'}
                      onClick={() => void addPlanQuestionToBank(q)}
                    >
                      {bankAdd ? <CheckCircle2 size={15} /> : <BookMarked size={15} />}
                      <span>{bankAdd ? '已在题库' : addingThis ? '加入中…' : '加入题库'}</span>
                    </button>
                    <button
                      type="button"
                      className={`ip-q-star-btn ${favorite ? 'is-on' : ''}`}
                      aria-pressed={favorite}
                      aria-label={favorite ? `取消收藏第 ${q.order} 题` : `收藏第 ${q.order} 题`}
                      title={favorite ? '取消收藏（按当前账号保存在本机浏览器）' : '收藏本题（按当前账号保存在本机浏览器）'}
                      onClick={() => togglePlanQuestionFavorite(q)}
                    >
                      <Star size={15} fill={favorite ? 'currentColor' : 'none'} />
                      <span>{favorite ? '已收藏' : '收藏'}</span>
                    </button>
                  </div>
                  <h4>{q.question}</h4>
                  {q.why && (
                    <p className="ip-question-why"><strong>为什么问：</strong>{q.why}</p>
                  )}
                  {(q.referenceAnswer || q.answerOutline.length > 0) && (
                    <div className="ip-reference-answer">
                      <h5>参考答案</h5>
                      <p>{q.referenceAnswer || q.answerOutline.join('；')}</p>
                    </div>
                  )}
                  <div className="ip-question-detail-grid">
                    {q.assess.length > 0 && (
                      <div>
                        <h5>考察点</h5>
                        <ul className="ip-chip-list">
                          {q.assess.map((item) => <li key={item}>{item}</li>)}
                        </ul>
                      </div>
                    )}
                    {q.followUps.length > 0 && (
                      <div>
                        <h5>可能追问</h5>
                        <ul>
                          {q.followUps.map((item) => <li key={item}>{item}</li>)}
                        </ul>
                      </div>
                    )}
                    {q.answerOutline.length > 0 && (
                      <div>
                        <h5>回答要点</h5>
                        <ul>
                          {q.answerOutline.map((item) => <li key={item}>{item}</li>)}
                        </ul>
                      </div>
                    )}
                  </div>
                </article>
                );
              })}
            </div>
            )}
          </div>

          {(plan.resumeRisks.length > 0 || plan.tips.length > 0 || plan.closingQuestions.length > 0) && (
            <div className="ip-summary-grid">
              {plan.resumeRisks.length > 0 && (
                <article className="ip-plan-card">
                  <h3><AlertTriangle size={14} /> 简历风险与待核实点</h3>
                  <ul>
                    {plan.resumeRisks.map((item) => <li key={item}>{item}</li>)}
                  </ul>
                </article>
              )}
              {plan.tips.length > 0 && (
                <article className="ip-plan-card">
                  <h3><Lightbulb size={14} /> 准备建议</h3>
                  <ul>
                    {plan.tips.map((item) => <li key={item}>{item}</li>)}
                  </ul>
                </article>
              )}
              {plan.closingQuestions.length > 0 && (
                <article className="ip-plan-card">
                  <h3><MessageSquare size={14} /> 建议反问</h3>
                  <ul>
                    {plan.closingQuestions.map((item) => <li key={item}>{item}</li>)}
                  </ul>
                </article>
              )}
            </div>
          )}

          <details className="ip-sources-card ip-bank-card" open={bankRefs.length > 0 && bankRefs.length <= 4}>
            <summary>
              <BookMarked size={14} /> 本应用个人题库参考（命中 {bankCited} / 共 {bankRefs.length} 题）
              <span className="ip-sources-provider">同一应用题库功能联动</span>
            </summary>
            {bankRefs.length > 0 ? (
              <ol className="ip-source-list ip-bank-list">
                {bankRefs.map((ref) => (
                  <li key={ref.id}>
                    <strong>{ref.id}</strong> · {ref.title}
                    <span>{ref.trackLabel} · {ref.typeLabel} · {ref.difficulty || '未分级'}</span>
                    {ref.question && <p>{ref.question}</p>}
                  </li>
                ))}
              </ol>
            ) : (
              <p className="ip-queries">本次没有命中个人题库，题目由模型按 JD 与简历新生成。</p>
            )}
          </details>

          <details className="ip-sources-card" open={plan.sources.length > 0 && plan.sources.length <= 4}>
            <summary>
              <Globe size={14} /> 联网检索来源（{plan.sources.length}）
              {plan.sources.length > 0 && <span className="ip-sources-provider">{plan.webSearch.provider}</span>}
            </summary>
            {plan.webSearch?.queries?.length > 0 && (
              <p className="ip-queries">
                检索词：{plan.webSearch.queries.map((q) => `「${q}」`).join(' ')}
              </p>
            )}
            {plan.sources.length > 0 ? (
              <ol className="ip-source-list">
                {plan.sources.map((source) => (
                  <li key={source.url}>
                    <a href={source.url} target="_blank" rel="noopener noreferrer">{source.title}</a>
                    <span>{source.hostname}</span>
                    {source.snippet && <p>{source.snippet}</p>}
                  </li>
                ))}
              </ol>
            ) : (
              <p className="ip-queries">{plan.webSearch?.error || '本次没有返回可展示的网页来源。'}</p>
            )}
          </details>

          <footer className="ip-plan-footer">
            <span>生成时间：{plan.generatedAt ? new Date(plan.generatedAt).toLocaleString('zh-CN') : '—'}</span>
            <span>通道：{plan.provider || '—'} / {plan.model || '—'}</span>
            {plan.latencyMs != null && <span>耗时：{(plan.latencyMs / 1000).toFixed(1)}s</span>}
            {plan.quota && <span>今日 AI 额度：{plan.quota.used}/{plan.quota.limit}</span>}
          </footer>
        </section>
      )}

      {previewHtml && (
        <div
          className="ip-preview-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="HTML 导出预览"
          onClick={() => setPreviewHtml('')}
        >
          <div className="ip-preview-modal" onClick={(event) => event.stopPropagation()}>
            <header className="ip-preview-header">
              <div>
                <strong>HTML 导出预览</strong>
                <span>与「导出 HTML」生成的内容一致，可滚动查看全文</span>
              </div>
              <div className="ip-preview-actions">
                <button type="button" className="ip-btn ip-btn-ghost" onClick={handleExportHtml}>
                  <Download size={14} /> 导出 HTML
                </button>
                <button type="button" className="ip-btn ip-btn-ghost" onClick={() => setPreviewHtml('')}>
                  <X size={14} /> 关闭
                </button>
              </div>
            </header>
            <iframe
              className="ip-preview-frame"
              title="面试计划 HTML 预览"
              srcDoc={previewHtml}
            />
          </div>
        </div>
      )}
    </div>
  );
};