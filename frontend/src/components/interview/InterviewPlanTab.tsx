import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  BookMarked,
  Briefcase,
  Building2,
  CheckCircle2,
  ClipboardList,
  Clock3,
  Download,
  Eye,
  FileText,
  Globe,
  Lightbulb,
  ListChecks,
  MessageSquare,
  RefreshCw,
  Search,
  Sparkles,
  Target,
  Upload,
  Wallet,
  X,
} from 'lucide-react';
import type {
  GeneratedInterviewJD,
  InterviewPlan,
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
  fetchInterviewPlanJob,
  fetchLatestInterviewPlanJob,
  isInterviewPlanJobActive,
  parseResumeFile,
  submitInterviewJDJob,
  submitInterviewPlanJob,
  type InterviewPlanJob,
} from '../../lib/interviewApi';
import {
  DEFAULT_PLAN_STYLES,
  PLAN_STYLE_OPTIONS,
  buildInterviewPlanHtml,
  buildInterviewPlanMarkdown,
  buildPlanFilename,
  downloadTextFile,
  estimatePlanQuestionCount,
  normalizePlanStyles,
} from '../../lib/interviewPlanExport';
import { userScopedStorage } from '../../lib/userScopedStorage';
import { useInterviewContextStore } from '../../stores/interviewContextStore';
import './InterviewPlanTab.css';

const STORAGE_KEY = 'p2.interview.plan.v1';
const DURATION_OPTIONS = [30, 45, 60, 90, 120];
const RESUME_ACCEPT = '.md,.markdown,.txt,.docx,.pdf';
const RESUME_MAX_BYTES = 5 * 1024 * 1024;
const PLAN_JOB_POLL_MS = 2000;
const PLAN_JOB_POLL_RETRY_MS = 3000;
const PLAN_JOB_MAX_POLL_FAILURES = 5;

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
const PLAN_STAGE_LABEL: Record<string, string> = {
  queued: '已进入队列，等待后台面试计划 worker 接单',
  starting: '后台 worker 已接单，准备开始生成',
  web_search: '① 联网检索岗位资料',
  bank: '② 检索个人题库参考题',
  generating: '③ 本地 LLM 正在生成结构化题目（120 分钟约 20 题通常需要 4~10 分钟）',
  retry_wait: '上一次尝试失败，已自动重新排队重试',
};
const JD_STAGE_LABEL: Record<string, string> = {
  queued: '已进入队列，等待后台面试计划 worker 接单',
  starting: '后台 worker 已接单，准备开始生成',
  web_search: '① 联网检索岗位职责与技能要求',
  generating: '② 本地 LLM 正在生成 Markdown JD',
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
  styles: InterviewPlanStyle[];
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
    styles: [...DEFAULT_PLAN_STYLES],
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
      styles: Array.isArray(parsed.styles)
        ? normalizePlanStyles(parsed.styles as InterviewPlanStyle[])
        : fallback.styles,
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

export const InterviewPlanTab: React.FC = () => {
  const initialRef = useRef<SavedPlanState | null>(null);
  if (!initialRef.current) initialRef.current = readSavedState();
  const initial = initialRef.current;

  const [company, setCompany] = useState(initial.company);
  const [role, setRole] = useState(initial.role);
  const [salary, setSalary] = useState(initial.salary);
  const [extra, setExtra] = useState(initial.extra);
  const [jd, setJd] = useState(initial.jd);
  const [resume, setResume] = useState(initial.resume);
  const [durationMinutes, setDurationMinutes] = useState(initial.durationMinutes);
  const [styles, setStyles] = useState<InterviewPlanStyle[]>(initial.styles);
  const [plan, setPlan] = useState<InterviewPlan | null>(initial.plan);
  const [jdMeta, setJdMeta] = useState<GeneratedInterviewJD | null>(initial.jdMeta);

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

  // 生成中状态完全由后台任务驱动：刷新后从任务接口恢复，不再靠组件内存里的布尔值。
  const generatingPlan = isInterviewPlanJobActive(planJob);
  const generatingJd = isInterviewPlanJobActive(jdJob);
  const activePlanJobId = generatingPlan && planJob ? planJob.id : null;
  const activeJdJobId = generatingJd && jdJob ? jdJob.id : null;
  // 本地模型流式输出预览：只截取尾部 5000 字展示，避免长计划把 DOM 拖重；完整结果仍等 done 后解析。
  const activeProgressText = generatingPlan
    ? (planJob?.progressText ?? '')
    : generatingJd
      ? (jdJob?.progressText ?? '')
      : '';
  const progressPreview = activeProgressText.length > 5000
    ? activeProgressText.slice(-5000)
    : activeProgressText;

  useEffect(() => {
    const el = streamPreviewRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [activeProgressText]);

  const estimatedCount = useMemo(
    () => estimatePlanQuestionCount(durationMinutes, styles),
    [durationMinutes, styles],
  );
  const setPlanDraftContext = useInterviewContextStore((state) => state.setPlanDraft);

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
          styles,
          plan,
          jdMeta,
          planJobId,
          jdJobId,
        } satisfies SavedPlanState),
      );
    } catch {
      // 存储配额满或隐私模式下忽略：不影响本次生成与导出。
    }
  }, [company, role, salary, extra, jd, resume, durationMinutes, styles, plan, jdMeta, planJobId, jdJobId]);

  const applyPlanJob = useCallback((job: InterviewPlanJob<InterviewPlan>) => {
    setPlanJob(job);
    if (job.status === 'done') {
      const result = job.result;
      if (result && Array.isArray(result.questions) && result.questions.length > 0) {
        setPlan(result);
        setError('');
        setNotice(
          result.webSearch?.used
            ? `面试计划已生成：联网搜索 MCP 提供了 ${result.sources.length} 条来源，共 ${result.questions.length} 道题。`
            : `面试计划已生成，但本次联网检索未返回来源，请留意核对时效性信息。`,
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
        setNotice(
          result.webSearch?.used
            ? `JD 已生成：先通过 ${result.webSearch.provider || '联网搜索 MCP'} 检索到 ${count} 条岗位资料，再结合资料生成。`
            : `JD 已生成，但联网检索没有返回来源${result.webSearch?.error ? `（${result.webSearch.error}）` : ''}，建议人工核对。`,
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

  const handleGenerateJd = async () => {
    if (role.trim().length < 2) {
      setError('请先填写目标岗位名称（至少 2 个字）。');
      return;
    }
    setError('');
    setNotice('');
    try {
      const job = await submitInterviewJDJob({
        company: company.trim(),
        role: role.trim(),
        salary: salary.trim(),
        extra: extra.trim(),
      });
      setJdJob(job);
      setJdJobId(job.id);
      if (job.deduped && isInterviewPlanJobActive(job)) {
        setNotice('检测到你有正在生成的 JD 任务，已直接恢复该任务进度（不会重复扣额度）。');
      }
    } catch (err) {
      setError(errText(err, 'JD 生成失败，请稍后重试。'));
    }
  };

  const handleGeneratePlan = async () => {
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
      });
      setPlanJob(job);
      setPlanJobId(job.id);
      if (job.deduped && isInterviewPlanJobActive(job)) {
        setNotice('检测到你有正在生成的面试计划任务，已直接恢复该任务进度（不会重复扣额度）。');
      }
    } catch (err) {
      setError(errText(err, '面试计划生成失败，请稍后重试。'));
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
      buildInterviewPlanHtml(plan),
      'text/html',
    );
  };

  const handlePreviewHtml = () => {
    if (!plan) return;
    // 用应用内弹层 iframe 预览，避免 blob 新标签页在部分浏览器被拦截成空白页。
    setPreviewHtml(buildInterviewPlanHtml(plan));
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
      const truncated = result.truncated
        ? `；原文件 ${result.originalChars} 字，超出 12000 字的部分已截断`
        : '';
      setNotice(`已从「${result.fileName}」解析简历（${result.chars} 字${truncated}），可直接在下方修改。`);
    } catch (err) {
      setError(errText(err, '简历文件解析失败，请换一个文件或直接粘贴简历文字。'));
    } finally {
      setParsingResume(false);
    }
  };

  const loadingSteps = generatingPlan
    ? [
        '① 调用联网搜索 MCP（阿里云百炼 WebSearch）检索岗位资料',
        '② 从本应用个人题库里检索与 JD / 简历最贴合的参考题',
        `③ 当前本地 LLM 结合 JD、简历、岗位资料与个人题库生成约 ${estimatedCount} 道开放式题`,
      ]
    : [
        '① 调用联网搜索 MCP（阿里云百炼 WebSearch）检索岗位职责与技能要求',
        '② 结合检索资料生成 Markdown JD',
      ];
  const activeStage = generatingPlan ? (planJob?.stage ?? 'queued') : (jdJob?.stage ?? 'queued');
  const activeStageStep = generatingPlan
    ? (PLAN_STAGE_STEP[activeStage] ?? 0)
    : (JD_STAGE_STEP[activeStage] ?? 0);
  const activeStageLabel = generatingPlan
    ? (PLAN_STAGE_LABEL[activeStage] ?? activeStage)
    : (JD_STAGE_LABEL[activeStage] ?? activeStage);
  const activeJobShortId = ((generatingPlan ? planJob?.id : jdJob?.id) ?? '').slice(0, 8);
  const bankRefs = plan?.bankReferences ?? [];
  const bankCited = plan?.bankCitedCount ?? plan?.questions.filter((q) => q.bankQuestionId).length ?? 0;

  return (
    <div className="ip-page">
      <section className="ip-builder" aria-label="模拟面试计划配置">
        <header className="ip-builder-head">
          <div>
            <span className="ip-eyebrow">AI MOCK INTERVIEW PLANNER</span>
            <h2>按目标岗位，排一套能直接照着面的计划</h2>
            <p>
              填公司、岗位和薪资，可让 AI 先联网检索再生成 JD，也可以直接用你自己的 JD 与简历。
              生成计划时会同步检索本应用「我的题库」里的高匹配题作为参考，题目数量按面试时长和风格自动收敛，
              只出问答题 / 场景题 / 项目追问 / 手写题，不出选择题。
            </p>
          </div>
          <div className="ip-count-preview">
            <span>预计题数</span>
            <strong>{estimatedCount}</strong>
            <em>{durationMinutes} 分钟 · {styles.length} 种风格</em>
          </div>
        </header>

        <div className="ip-form-grid ip-form-grid-3">
          <label className="ip-field">
            <span><Building2 size={13} /> 目标公司 / 团队</span>
            <input
              value={company}
              onChange={(event) => setCompany(event.target.value)}
              placeholder="例如：某 AI 应用团队（可留空）"
              maxLength={80}
            />
          </label>
          <label className="ip-field">
            <span><Briefcase size={13} /> 岗位名称</span>
            <input
              value={role}
              onChange={(event) => setRole(event.target.value)}
              placeholder="例如：AI Agent 开发工程师"
              maxLength={80}
            />
          </label>
          <label className="ip-field">
            <span><Wallet size={13} /> 薪资范围</span>
            <input
              value={salary}
              onChange={(event) => setSalary(event.target.value)}
              placeholder="例如：10-20K"
              maxLength={40}
            />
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
                  ? `联网检索已使用 · ${jdMeta.webSearch.sourceCount} 条来源`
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

        <div className="ip-options-grid">
          <div className="ip-option-block">
            <div className="ip-option-head">
              <h3><Clock3 size={15} /> 面试时长</h3>
              <span>约 <strong>{estimatedCount}</strong> 道题（按每题含追问估算）</span>
            </div>
            <div className="ip-duration-row">
              {DURATION_OPTIONS.map((minutes) => (
                <button
                  key={minutes}
                  type="button"
                  className={`ip-duration-pill ${durationMinutes === minutes ? 'is-active' : ''}`}
                  onClick={() => setDurationMinutes(minutes)}
                  disabled={generatingPlan || generatingJd}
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
                  disabled={generatingPlan || generatingJd}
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
          <div className="ip-flow-hint">
            <Globe size={14} />
            <span>
              生成计划固定三步：<strong>① 联网搜索 MCP 检索最新岗位资料</strong> → <strong>② 检索本应用个人题库参考题</strong> → <strong>③ LLM 结合 JD、简历与题源排题</strong>。
              当前模型走系统配置的双通道策略，不会改动你原来的外网参数。
            </span>
          </div>
          <button
            type="button"
            className="ip-btn ip-btn-primary ip-btn-xl"
            onClick={() => { void handleGeneratePlan(); }}
            disabled={generatingPlan || generatingJd || parsingResume}
          >
            {generatingPlan ? <RefreshCw size={15} className="ip-spin" /> : <Sparkles size={15} />}
            {generatingPlan ? '正在生成面试计划…' : `生成模拟面试计划（约 ${estimatedCount} 题）`}
          </button>
        </div>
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
                  <span>已输出 {activeProgressText.length.toLocaleString()} 字符</span>
                </div>
                <pre ref={streamPreviewRef} className="ip-stream-body">{progressPreview}</pre>
                <p className="ip-stream-foot">
                  先在下面预览模型正在写的内容；完成后会自动解析为结构化题目并替换为正式计划。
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
              <span className="ip-plan-eyebrow">MOCK INTERVIEW PLAN · 淡蓝计划面板</span>
              <h2>{plan.title}</h2>
              <div className="ip-plan-meta">
                <span><Building2 size={12} /> {plan.company || '未指定公司'}</span>
                <span><Briefcase size={12} /> {plan.role}</span>
                <span><Wallet size={12} /> {plan.salary || '薪资未指定'}</span>
                <span><Clock3 size={12} /> {plan.durationMinutes} 分钟</span>
                <span><ListChecks size={12} /> {plan.questions.length} 道题</span>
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
              <h3><Clock3 size={14} /> 面试节奏（{plan.durationMinutes} 分钟）</h3>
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
              <h3><MessageSquare size={16} /> 面试题（{plan.questions.length} 道）</h3>
              <span>全部为开放式问答 / 场景 / 项目追问 / 手写题，不含选择题</span>
            </div>
            <div className="ip-question-list">
              {plan.questions.map((q) => (
                <article key={`${q.order}-${q.question.slice(0, 24)}`} className="ip-question-card">
                  <div className="ip-question-head">
                    <span className="ip-question-num">{q.order}</span>
                    <div className="ip-question-tags">
                      <span className={`ip-tag ${typeTone(q.type)}`}>{q.typeLabel}</span>
                      <span className="ip-tag ip-tag-diff">{q.difficulty}</span>
                      <span className="ip-tag ip-tag-time">约 {q.minutes} 分钟</span>
                      {q.bankQuestionId && (
                        <span className="ip-tag ip-tag-bank">我的题库 · {q.bankQuestionId}</span>
                      )}
                    </div>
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
              ))}
            </div>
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