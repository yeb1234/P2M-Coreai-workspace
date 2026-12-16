import {
  useCalendarStore,
  useInterviewContextStore,
  useMdNotesStore,
  useNotesStore,
  usePomodoroStore,
  useScheduleStore,
  useTimeCenterStore,
  useUIStore,
  useVideoStore,
} from '../stores';
import { selectTodoProjection } from './projections/todo';
import { profileForQuestion } from '../data/interview/projectProfiles';
import type { InterviewPlanContext, InterviewPlanQuestionContext } from '../stores/interviewContextStore';
import { getItemsForCalendarDates, getScheduleItemsForDate } from './projections/calendar';
import { datePart, timePart } from './scheduleTime';
import { toLocalDateString } from './date';
import { endOfWeek, eachDayOfInterval, parseISO, startOfWeek } from 'date-fns';
import { PHASE_LABELS, type ScheduleItem } from '../types';
import type { VideoItem } from './videoApi';

const MAX_CONTEXT_CHARS = 12000;
const MAX_TRANSCRIPT_CHARS = 6000;
const MAX_NOTE_CHARS = 5000;
const MAX_MD_NOTE_CHARS = 60000;

// 新接入页面的上下文长度上限：每个 builder 单独截断，避免某一页数据膨胀挤占提示词。
const MAX_TODO_CONTEXT_CHARS = 1200;
const MAX_CALENDAR_CONTEXT_CHARS = 1200;
const MAX_POMODORO_CONTEXT_CHARS = 800;
const MAX_TIMECENTER_CONTEXT_CHARS = 1000;

const TODO_SAMPLE_LIMIT = 5;
const CALENDAR_SAMPLE_LIMIT = 5;
const REMINDER_SAMPLE_LIMIT = 5;
const ALARM_SAMPLE_LIMIT = 5;
const COUNTDOWN_SAMPLE_LIMIT = 3;
const CLOCK_SAMPLE_LIMIT = 4;
const SAMPLE_TEXT_CHARS = 120;

const TODO_STATUS_LABELS: Record<string, string> = {
  all: '全部',
  pending: '待处理',
  in_progress: '进行中',
  completed: '已完成',
};

const TODO_PRIORITY_LABELS: Record<string, string> = {
  high: '高',
  medium: '中',
  low: '低',
  green: '常规',
};

const CALENDAR_ITEM_TYPE_LABELS: Record<string, string> = {
  todo: '待办',
  event: '日程',
};

const INTERVIEW_TAB_LABELS: Record<string, string> = {
  all: '题库',
  general: '常规题',
  project: '我的项目追问',
  handwrite: '手撕代码',
  mock: '模拟面试',
  plan: 'AI 面试计划',
  books: '原书',
  knowledge: '知识库',
};

const INTERVIEW_TYPE_LABELS: Record<string, string> = {
  concept: '概念题',
  code: '代码题',
  handwrite: '手写题',
  debug: '改错题',
  scenario: '场景题',
  compare: '对比题',
  troubleshoot: '排障题',
  system: '系统设计题',
  project: '项目深挖题',
  behavioral: '行为面试题',
};

// 没有专属结构化上下文的页面，至少把路由名告诉模型。
// 否则用户在工作台问「当前是什么页面」，助手只能回答「无法确定」，
// 但它明明能看到左侧导航和页面标题。
const VIEW_LABELS: Record<string, string> = {
  dashboard: '工作台',
  todo: '待办事项',
  calendar: '日历看板',
  calendar2: '周历',
  notes: '便签',
  mdnotes: 'Markdown 笔记',
  pomodoro: '番茄钟',
  timecenter: '时间中心',
  learning: '学习路径',
  journey: '学习轨迹',
  video: 'IT 视频站',
  videopreview: '视频预览',
  media: '媒体库',
  transcribe: '转写工作台',
  stats: '数据统计',
  reader: '阅读器',
  snippets: '代码片段',
  habits: '习惯追踪',
  flashcards: '闪卡记忆',
  bookmarks: '书签收藏',
  health: '健康助手',
  compare: '产品对比',
  shop: '电商中心',
  esports: '赛事数据',
  tokens: 'Token 用量',
  leetcode: 'LeetCode',
  interview: '面试 Agent',
  codenav: '编程导航',
  aiagent: 'AI Agent',
  openclaw: 'OpenClaw',
  hermes: 'Hermes',
  settings: '设置',
};

export interface AssistantPageNote {
  title: string;
  markdown: string;
  surface: 'sticky' | 'md';
}

export interface AssistantPageContext {
  kind: 'video' | 'notes' | 'interview' | 'schedule' | 'todo' | 'calendar' | 'pomodoro' | 'timecenter' | 'none';
  label: string;
  promptContext: string;
  /** 当前笔记的完整正文，供聊天工具保存；不在提示词里展开。 */
  notePayload?: AssistantPageNote;
  /** AI 保存笔记后应该写回哪个页面：便签墙 / Markdown 笔记。 */
  noteTarget?: 'sticky' | 'md';
}

function truncateText(value: string | null | undefined, max: number): string {
  const text = (value || '').trim();
  if (text.length <= max) return text;
  return `${text.slice(0, max)}\n...[已截断 ${text.length - max} 字]`;
}

function formatTime(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds || 0));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

function buildTranscript(video: VideoItem): string {
  const segments = video.transcript_segments || [];
  if (segments.length > 0) {
    return truncateText(
      segments
        .map((segment) => `[${formatTime(segment.start)}-${formatTime(segment.end)}] ${segment.text}`)
        .join('\n'),
      MAX_TRANSCRIPT_CHARS
    );
  }
  return truncateText(video.transcription, MAX_TRANSCRIPT_CHARS);
}

function buildVideoContext(video: VideoItem | null): AssistantPageContext {
  if (!video) {
    return {
      kind: 'none',
      label: '视频页：当前没有打开具体视频',
      promptContext: '当前页面：IT 视频站\n当前没有打开具体视频，只能确认页面名称；不要猜测视频标题或字幕。',
    };
  }

  const summary = truncateText(video.summary, 2200);
  const transcript = buildTranscript(video);
  const parts = [
    `当前页面：视频`,
    `标题：${video.title}`,
    video.category_path ? `文件夹：${video.category_path}` : '',
    video.duration ? `时长：${formatTime(video.duration)}` : '',
    summary ? `\n[AI 总结]\n${summary}` : '',
    transcript ? `\n[字幕/转写]\n${transcript}` : '',
  ].filter(Boolean);

  return {
    kind: 'video',
    label: summary || transcript ? `已探测当前视频：${video.title}` : `当前视频暂无总结/字幕：${video.title}`,
    promptContext: truncateText(parts.join('\n'), MAX_CONTEXT_CHARS),
  };
}

function buildNotesContext(): AssistantPageContext {
  const notesState = useNotesStore.getState();
  const activeId = useUIStore.getState().activeNoteId;
  const activeNote = activeId ? notesState.notes.find((note) => note.id === activeId) : null;

  if (activeNote) {
    const body = [
      `当前页面：便签`,
      `当前便签标题：${activeNote.title}`,
      activeNote.tag ? `标签：${activeNote.tag}` : '',
      `更新时间：${new Date(activeNote.updatedAt).toLocaleString('zh-CN')}`,
      `\n[便签正文]\n${truncateText(activeNote.content, MAX_NOTE_CHARS) || '空便签'}`,
    ].filter(Boolean).join('\n');
    return {
      kind: 'notes',
      label: `已探测当前便签：${activeNote.title}`,
      promptContext: truncateText(body, MAX_CONTEXT_CHARS),
      noteTarget: 'sticky',
      // 便签页也要把完整正文交给保存工具；否则模型只看到 9000 字提示词，
      // 保存时正文会缺失或截断。
      notePayload: {
        title: activeNote.title.slice(0, 240),
        markdown: activeNote.content.slice(0, MAX_MD_NOTE_CHARS),
        surface: 'sticky',
      },
    };
  }

  const recentNotes = [...notesState.notes]
    .sort((a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime())
    .slice(0, 5);
  if (recentNotes.length === 0) {
    return {
      kind: 'notes',
      label: '便签页暂无便签',
      promptContext: '当前页面：便签\n暂无便签内容。',
      noteTarget: 'sticky',
      // 没有打开的便签时也要把页面归属带给保存工具，否则会按默认落进笔记页。
      notePayload: { title: '', markdown: '', surface: 'sticky' },
    };
  }

  const body = [
    '当前页面：便签',
    '[最近更新的便签摘要]',
    ...recentNotes.map((note, index) => {
      const content = truncateText(note.content, 700) || '空便签';
      return `${index + 1}. ${note.title}${note.tag ? ` #${note.tag}` : ''}\n${content}`;
    }),
  ].join('\n\n');

  return {
    kind: 'notes',
    label: `已探测便签页：${recentNotes.length} 条最近便签`,
    promptContext: truncateText(body, MAX_CONTEXT_CHARS),
    noteTarget: 'sticky',
  };
}

function buildMdNotesContext(): AssistantPageContext {
  const state = useMdNotesStore.getState();
  const active = state.notes.find(
    (note) => note.id === state.activeNoteId && !note.trashedAt
  );
  if (!active) {
    return {
      kind: 'notes',
      label: '笔记页：当前没有打开的笔记',
      promptContext: '当前页面：笔记\n当前没有打开的笔记。',
      noteTarget: 'md',
      notePayload: { title: '', markdown: '', surface: 'md' },
    };
  }

  const body = [
    '当前页面：笔记',
    `当前笔记标题：${active.title}`,
    active.tags.length ? `标签：${active.tags.join(', ')}` : '',
    '保存这篇笔记时，完整正文会随请求一并交给聊天工具；这里只展示开头。',
    `\n[笔记正文开头]\n${truncateText(active.markdown, MAX_NOTE_CHARS) || '空笔记'}`,
  ].filter(Boolean).join('\n');

  return {
    kind: 'notes',
    label: `已探测当前笔记：${active.title}`,
    promptContext: truncateText(body, MAX_CONTEXT_CHARS),
    notePayload: {
      title: active.title.slice(0, 240),
      markdown: active.markdown.slice(0, MAX_MD_NOTE_CHARS),
      surface: 'md',
    },
    noteTarget: 'md',
  };
}

function formatPlanQuestionForAssistant(question: InterviewPlanQuestionContext): string {
  const reference = question.referenceAnswer
    ? `参考答案：${truncateText(question.referenceAnswer, 360)}`
    : question.answerOutline.length
      ? `参考要点：${truncateText(question.answerOutline.slice(0, 5).join('；'), 360)}`
      : '';
  return [
    `第${question.order}题｜${question.typeLabel || '面试题'}｜${question.difficulty || '难度未标'}｜约${question.minutes || '?'}分钟${question.bankQuestionId ? `｜原题库：${question.bankQuestionId}` : ''}`,
    `题干：${truncateText(question.question, 500)}`,
    question.why ? `为什么问：${truncateText(question.why, 180)}` : '',
    question.assess.length ? `考察点：${question.assess.slice(0, 5).join('；')}` : '',
    reference,
    question.followUps.length ? `可能追问：${question.followUps.slice(0, 4).join('；')}` : '',
  ].filter(Boolean).join('\n');
}

function buildGeneratedPlanContext(planContext: InterviewPlanContext): string {
  const lines = [
    `[当前生成计划题目清单（页面正在显示；用户说“第二题 / 第2题 / 这题”时按下列题号定位，不要反问是哪道题）]`,
    `计划标题：${planContext.title || '未命名面试计划'}`,
    `公司与岗位：${planContext.company || '未指定公司'} / ${planContext.role || '未填写岗位'}；薪资：${planContext.salary || '未指定'}；总时长：${planContext.durationMinutes || '?'} 分钟；共 ${planContext.questions.length} 道题`,
    ...planContext.questions.map((question) => formatPlanQuestionForAssistant(question)),
  ];
  return lines.join('\n');
}

function buildInterviewContext(): AssistantPageContext {
  const { tab, activeQuestion, activeArticle, bookLocation, projectGroups, planDraft, planContext } = useInterviewContextStore.getState();
  const tabLabel = INTERVIEW_TAB_LABELS[tab] || tab;
  const hasGeneratedPlan = tab === 'plan' && Boolean(planContext && planContext.questions.length > 0);
  const projectGroupLine = tab === 'project' && projectGroups?.length
    ? `项目题分组（共 ${projectGroups.reduce((sum, group) => sum + group.count, 0)} 题）：${
        projectGroups.map((group) => `${group.label} ${group.count} 题（已掌握 ${group.mastered}）`).join('；')
      }`
    : '';
  const bookLine = tab === 'books' && bookLocation
    ? `当前正在阅读：书${bookLocation.bookId} p.${bookLocation.page} / ${bookLocation.totalPages}（${bookLocation.title}）`
    : '';
  const bookText = tab === 'books' && bookLocation?.text
    ? `\n[当前书页原文开头]\n${truncateText(bookLocation.text, 2400)}`
    : '';
  const excerptLimit = hasGeneratedPlan ? 700 : 1600;
  const planDraftText = tab === 'plan' && planDraft
    ? [
        '\n[AI 面试计划表单快照]',
        `公司：${planDraft.company || '未填'}；岗位：${planDraft.role || '未填'}；薪资：${planDraft.salary || '未填'}`,
        `时长：${planDraft.durationMinutes} 分钟；风格：${planDraft.styles.join('、') || '默认'}；已生成计划：${planDraft.hasPlan ? '是' : '否'}`,
        planDraft.jdExcerpt ? `\n[当前 JD 摘要]\n${truncateText(planDraft.jdExcerpt, excerptLimit)}` : '',
        planDraft.resumeExcerpt ? `\n[当前简历摘要]\n${truncateText(planDraft.resumeExcerpt, excerptLimit)}` : '',
      ].filter(Boolean).join('\n')
    : '';
  const planContextText = hasGeneratedPlan && planContext
    ? buildGeneratedPlanContext(planContext)
    : '';

  if (!activeQuestion && tab === 'knowledge' && activeArticle) {
    const body = [
      '当前页面：面试题库',
      '当前标签：知识库',
      `当前知识库文章：${activeArticle.id} · ${activeArticle.title}`,
      `分类：${activeArticle.category}｜阅读时长：${activeArticle.readingMinutes} 分钟`,
      activeArticle.subtitle ? `副标题：${activeArticle.subtitle}` : '',
      activeArticle.tags.length ? `标签：${activeArticle.tags.join(' / ')}` : '',
      `\n[摘要]\n${truncateText(activeArticle.summary, 1200)}`,
      `\n[正文开头]\n${truncateText(activeArticle.body, 1800)}`,
      activeArticle.relatedQuestions.length
        ? `\n关联题目：${activeArticle.relatedQuestions.join('、')}`
        : '',
      '\n当前标签对应功能：',
      '- 优先依据当前文章回答，引用文章标题；需要题目时再检索题库。',
      '- 用户问「这篇文章」时，指向上面的文章，不要反问是哪一篇。',
      '- 用户明确要视频/课程时：检索站内视频，给《标题》和时间点；没有就如实说。',
    ].filter(Boolean).join('\n');

    return {
      kind: 'interview',
      label: `已探测当前知识库文章：${activeArticle.title}`,
      promptContext: truncateText(body, MAX_CONTEXT_CHARS),
    };
  }

  if (!activeQuestion) {
    if (tab === 'plan') {
      if (hasGeneratedPlan && planContext) {
        const body = [
          '当前页面：面试题库',
          '当前标签：AI 面试计划',
          `当前页面正在显示已经生成的模拟面试计划：《${planContext.title || '未命名面试计划'}》，共 ${planContext.questions.length} 道题。`,
          planContextText,
          planDraftText,
          '\n当前页面规则：',
          '- 用户说「第N题 / 第二题 / 这题 / 这第一题 / 第2题咋回事」时，直接定位到 [当前生成计划题目清单] 的第 N 题，先点明题号与题型，再解释题干、为什么问、考察点、参考答案和可能追问。',
          '- 不要反问是哪一道题，也不要说“当前页面没打开具体题目”；这里说的第 N 题就是当前生成计划里的第 N 题，不是泛指题库。',
          '- 需要核对原题或项目真实状态时，调用 get_interview_question / get_project_status / search_my_interview_archives；不要编造项目指标和边界。',
        ].filter(Boolean).join('\n');
        return {
          kind: 'interview',
          label: `已探测 AI 面试计划：共 ${planContext.questions.length} 题`,
          promptContext: truncateText(body, MAX_CONTEXT_CHARS),
        };
      }
      return {
        kind: 'interview',
        label: '已探测 AI 面试计划页',
        promptContext: [
          '当前页面：面试题库',
          '当前标签：AI 面试计划',
          '当前没有打开具体题目。',
          '这一页负责：按目标岗位/薪资生成 JD、载入或上传简历、按面试时长和风格生成带参考答案的模拟面试计划，并导出 Markdown/HTML。',
          '用户问 JD、薪资区间、简历解析、面试时长、题量、出题风格、计划导出或参考答案时，直接围绕这些表单字段和生成结果给可执行说明。',
          '不要声称已经替用户点击生成/上传/导出按钮；如果页面动作未由前端动作系统执行，只能给出操作步骤或提示用户点击对应按钮。',
          '当前页面还没有展示生成后的计划结果；如果用户问第几题，请先确认计划是否已生成或让他重新生成。',
          planDraftText,
        ].join('\n'),
      };
    }

    if (tab === 'books' && bookLocation) {
      const body = [
        '当前页面：面试题库',
        '当前标签：原书',
        bookLine,
        '当前没有打开具体题目。',
        '用户问「这一页/这段/这里讲什么」时，指当前书页；只依据当前书页原文回答，不要虚构其他页。',
        bookText,
        '\n当前标签对应功能：',
        '- 原书：按书页和章节定位，不虚构原文。',
        '- 如果用户问某道题，先问题号或让用户从题库点开题目。',
      ].filter(Boolean).join('\n');
      return {
        kind: 'interview',
        label: `已探测原书页：书${bookLocation.bookId} p.${bookLocation.page}`,
        promptContext: truncateText(body, MAX_CONTEXT_CHARS),
      };
    }

    return {
      kind: 'interview',
      label: `已探测面试题库页：${tabLabel}`,
      promptContext: [
        '当前页面：面试题库',
        `当前标签：${tabLabel}`,
        projectGroupLine,
        '当前没有打开具体题目。',
        tab === 'knowledge' ? '当前也没有打开知识库文章。' : '',
        '可用能力：检索整套题库、检索面试知识库、按用户要求推荐站内视频。',
        tab === 'plan'
          ? 'AI 面试计划页可讨论 JD、简历、时长、题量、风格、答案详略和导出；不要把它当成单题模拟评分页。'
          : '',
        tab === 'handwrite' ? '当前是手撕代码独立入口；用户没要求时不要主动提高算法题优先级。' : '',
        '用户如果问「这题」，先请他在题库里点开一道题，或让他在问题里带题号/标题。',
        tab === 'knowledge' ? '用户如果问「这篇文章」，先请他在知识库列表里点开一篇。' : '',
        planDraftText,
      ].filter(Boolean).join('\n'),
    };
  }

  const typeLabel = INTERVIEW_TYPE_LABELS[activeQuestion.type] || activeQuestion.type;
  const profile = profileForQuestion(activeQuestion);
  const profileLines = profile
    ? [
        `\n[我的项目背景：${profile.name}]`,
        profile.summary,
        ...profile.proofs.slice(0, 4).map((item) => `- ${item}`),
        `回答边界：${profile.boundaries.join('；')}`,
      ].join('\n')
    : '';
  const body = [
    '当前页面：面试题库',
    `当前标签：${tabLabel}`,
    projectGroupLine,
    `当前题目：${activeQuestion.id} · ${activeQuestion.title}`,
    `题型：${typeLabel}｜难度：${activeQuestion.difficulty}`,
    `分组：${activeQuestion.groupLabel}${activeQuestion.resumeGroupLabel ? `｜简历组：${activeQuestion.resumeGroupLabel}` : ''}`,
    activeQuestion.chapter ? `章节：${activeQuestion.chapter}` : '',
    activeQuestion.bookId && activeQuestion.bookPage
      ? `原书定位：书${activeQuestion.bookId} p.${activeQuestion.bookPage}`
      : '',
    tab === 'books' && bookLine ? `\n[当前书页]\n${bookLine}${bookText}` : '',
    `\n[题干]\n${truncateText(activeQuestion.question, 1200)}`,
    activeQuestion.contextNote ? `\n[题干指代说明]\n${activeQuestion.contextNote}` : '',
    profileLines,
    activeQuestion.rubric.length
      ? `\n[评分点]\n${activeQuestion.rubric.map((item) => `- ${item}`).join('\n')}`
      : '',
    activeQuestion.followUps.length
      ? `\n[常见追问]\n${activeQuestion.followUps.map((item) => `- ${item}`).join('\n')}`
      : '',
    activeQuestion.oralAnswer
      ? `\n[面试口述版]\n${truncateText(activeQuestion.oralAnswer, 900)}`
      : '',
    `\n[学习详解开头]\n${truncateText(activeQuestion.answer, 2200)}`,
    activeQuestion.tags.length ? `\n标签：${activeQuestion.tags.join(' / ')}` : '',
    tab === 'plan' ? planDraftText : '',
    '\n当前标签对应功能：',
    tab === 'mock'
      ? '- 模拟面试：优先按面试口述版和评分点给分、指出缺口、模拟面试官追问；要求用户先自己作答，不要一上来替他写长答案。'
      : tab === 'plan'
        ? '- AI 面试计划：围绕 JD、简历、时长、题量、风格、参考答案和导出给建议；计划答案保持可口述长度，不要把学习详解整段塞进计划。'
        : tab === 'knowledge'
          ? '- 知识库：优先检索专题文章，再回到题目。'
          : tab === 'books'
            ? '- 原书/学习观看：可以结合书页和学习详解展开，讲清背景、推导和易错点。'
            : tab === 'handwrite'
              ? '- 手撕代码是独立低优先级入口：只在用户明确要算法/手写练习时展开，不主动替代项目题。'
              : '- 题库/项目题：先消解题干里的项目简称和历史边界，再讲题、追问、找同类题、按评分点检查答案。',
    '- 用户明确要视频/课程时：检索站内视频，给《标题》和时间点；没有就如实说。',
  ].filter(Boolean).join('\n');

  return {
    kind: 'interview',
    label: `已探测当前题目：${activeQuestion.id} · ${activeQuestion.title}`,
    promptContext: truncateText(body, MAX_CONTEXT_CHARS),
  };
}

// ─── 敏感字段过滤 ───

/**
 * 疑似密钥 / 凭证类字段名。任何对象进入提示词前都要按这个名单过一遍，
 * API key、LLM 密钥、token、密码等一律不得出现在 prompt 里。
 */
const SENSITIVE_KEY_SOURCE =
  'api[_-]?key|secret|token|password|passwd|credential|private[_-]?key|access[_-]?key|authorization';
const SENSITIVE_KEY_PATTERN = new RegExp(`(${SENSITIVE_KEY_SOURCE})`, 'i');

/** 从记录里剔除疑似密钥字段，返回安全子集（键名命中即丢弃整项，不回显值）。 */
export function filterSensitiveRecord(record: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(record).filter(([key]) => !SENSITIVE_KEY_PATTERN.test(key)),
  );
}

/** 把自由文本里夹带的 `key=value` / JSON 密钥对打码，避免密钥随标题/描述泄漏。 */
export function redactSensitiveText(value: string): string {
  return value
    // 先处理引号包裹的 JSON 样式："secret": "yyy" / 'secret': 'yyy'
    .replace(
      new RegExp(`(["']?)(${SENSITIVE_KEY_SOURCE})\\1\\s*:\\s*["'][^"']*["']`, 'gi'),
      (_m, quote: string, key: string) => `${quote}${key}${quote}: "[已隐藏]"`,
    )
    // 再处理裸值样式：apiKey=xxx / token: xxx
    .replace(
      new RegExp(`(["']?(?:${SENSITIVE_KEY_SOURCE})["']?\\s*[:=]\\s*)[^\\s,;"']+`, 'gi'),
      '$1[已隐藏]',
    );
}

function safeSampleText(value: string | null | undefined, max: number = SAMPLE_TEXT_CHARS): string {
  return redactSensitiveText(truncateText(value, max));
}

// ─── Todo ───

function buildTodoContext(): AssistantPageContext {
  const schedule = useScheduleStore.getState();
  const projection = selectTodoProjection(schedule.items, undefined, schedule.itemOrder);
  const filter = schedule.filter;
  const query = filter.searchQuery.trim().toLowerCase();

  const matchesFilter = (todo: ScheduleItem): boolean => {
    if (filter.priority && todo.priority !== filter.priority) return false;
    if (filter.status !== 'all' && todo.status !== filter.status) return false;
    if (!query) return true;
    return todo.title.toLowerCase().includes(query) || todo.description.toLowerCase().includes(query);
  };

  const samples = projection.priorityQueue.filter(matchesFilter).slice(0, TODO_SAMPLE_LIMIT);

  const filterParts = [`状态：${TODO_STATUS_LABELS[filter.status] ?? filter.status}`];
  if (filter.priority) filterParts.push(`优先级：${TODO_PRIORITY_LABELS[filter.priority] ?? filter.priority}`);
  if (query) filterParts.push(`搜索：${safeSampleText(filter.searchQuery, 60)}`);

  const lines = [
    '当前页面：待办事项',
    `当前筛选：${filterParts.join('，')}`,
    `今日到期：${projection.todayCounts.done}/${projection.todayCounts.total} 已完成`,
    `进行中：${projection.counts.inProgress} 条`,
    `已逾期：${projection.overdue.length} 条`,
  ];

  if (samples.length > 0) {
    lines.push('', '[当前可见待办（前 5 条）]');
    samples.forEach((todo, index) => {
      const due = todo.dueAt ? `，截止 ${datePart(todo.dueAt)} ${timePart(todo.dueAt)}` : '';
      lines.push(
        `${index + 1}. ${safeSampleText(todo.title)}（${TODO_STATUS_LABELS[todo.status] ?? todo.status}${due}）`,
      );
    });
  } else {
    lines.push('', '当前筛选下没有可见待办。');
  }

  return {
    kind: 'todo',
    label: '已探测待办事项页',
    promptContext: truncateText(lines.join('\n'), MAX_TODO_CONTEXT_CHARS),
  };
}

// ─── Calendar（含日历 2 周历） ───

function formatCalendarItem(item: ScheduleItem, withDate: boolean): string {
  const typeLabel = CALENDAR_ITEM_TYPE_LABELS[item.type] ?? item.type;
  const time = item.startAt ? timePart(item.startAt) : '时间未设置';
  const datePrefix = withDate && item.startAt ? `${datePart(item.startAt)} ` : '';
  return `${safeSampleText(item.title)}（${typeLabel}，${datePrefix}${time}）`;
}

function buildCalendarContext(view: 'calendar' | 'calendar2'): AssistantPageContext {
  const calendar = useCalendarStore.getState();
  const schedule = useScheduleStore.getState();
  const selected = calendar.selectedDate ?? toLocalDateString(new Date());

  const dayItems = getScheduleItemsForDate(schedule.items, selected).sort(
    (a, b) => new Date(a.startAt ?? 0).getTime() - new Date(b.startAt ?? 0).getTime(),
  );

  const weekAnchor = parseISO(selected);
  const weekStart = startOfWeek(weekAnchor, { weekStartsOn: 0 });
  const weekEnd = endOfWeek(weekStart, { weekStartsOn: 0 });
  const weekDates = eachDayOfInterval({ start: weekStart, end: weekEnd }).map((date) => toLocalDateString(date));
  const weekItems = getItemsForCalendarDates(schedule.items, weekDates).sort(
    (a, b) => new Date(a.startAt ?? 0).getTime() - new Date(b.startAt ?? 0).getTime(),
  );

  const label = view === 'calendar2' ? '周历' : '日历看板';
  const lines = [`当前页面：${label}`, `当前选中日期：${selected}`, `当日条目：${dayItems.length} 条`];

  const daySamples = dayItems.slice(0, CALENDAR_SAMPLE_LIMIT);
  if (daySamples.length > 0) {
    lines.push('[当日安排（前 5 条）]');
    daySamples.forEach((item, index) => lines.push(`${index + 1}. ${formatCalendarItem(item, false)}`));
  }

  if (view === 'calendar2') {
    lines.push(`本周条目：${weekItems.length} 条`);
    const weekSamples = weekItems.slice(0, CALENDAR_SAMPLE_LIMIT);
    if (weekSamples.length > 0) {
      lines.push('[本周安排（前 5 条）]');
      weekSamples.forEach((item, index) => lines.push(`${index + 1}. ${formatCalendarItem(item, true)}`));
    }
  }

  return {
    kind: 'calendar',
    label: `已探测${label}页面`,
    promptContext: truncateText(lines.join('\n'), MAX_CALENDAR_CONTEXT_CHARS),
  };
}

// ─── Pomodoro ───

function buildPomodoroContext(): AssistantPageContext {
  const pomodoro = usePomodoroStore.getState();
  const { timer } = pomodoro;
  const phaseLabel = PHASE_LABELS[timer.phase] ?? timer.phase;
  const stats = pomodoro.getTodayStats();

  const lines = ['当前页面：番茄钟'];
  if (timer.status === 'idle') {
    lines.push('当前未在计时。');
  } else {
    lines.push(`当前阶段：${phaseLabel}（${timer.status === 'paused' ? '已暂停' : '进行中'}）`);
    lines.push(`剩余时间：${formatTime(timer.timeRemaining)}`);
  }

  const linkedTodo = timer.linkedTodoId
    ? useScheduleStore.getState().items[timer.linkedTodoId]
    : null;
  if (linkedTodo && !linkedTodo.deletedAt) {
    lines.push(`关联待办：${safeSampleText(linkedTodo.title)}`);
  } else if (timer.linkedTodoId) {
    lines.push('关联待办：（原待办已删除）');
  }

  lines.push(`今日专注：${stats.totalPomodoros} 个番茄 / ${stats.totalMinutes} 分钟`);

  return {
    kind: 'pomodoro',
    label: '已探测番茄钟页',
    promptContext: truncateText(lines.join('\n'), MAX_POMODORO_CONTEXT_CHARS),
  };
}

// ─── Time Center ───

function formatCountdown(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds || 0));
  const minutes = Math.floor(safe / 60);
  const rest = safe % 60;
  return rest > 0 ? `${minutes} 分 ${rest} 秒` : `${minutes} 分钟`;
}

function buildTimeCenterContext(): AssistantPageContext {
  const center = useTimeCenterStore.getState();
  const lines = ['当前页面：时间中心'];

  const activeReminders = center.reminders.filter((item) => item.enabled && !item.triggeredAt);
  lines.push(`活动提醒：${activeReminders.length} 条`);
  activeReminders.slice(0, REMINDER_SAMPLE_LIMIT).forEach((item, index) => {
    const time = item.remindAt ? timePart(item.remindAt) : '时间未设置';
    lines.push(`${index + 1}. ${safeSampleText(item.title)}（${time}）`);
  });

  const activeAlarms = center.alarms.filter((item) => item.enabled);
  lines.push(`闹钟：${activeAlarms.length} 个`);
  activeAlarms.slice(0, ALARM_SAMPLE_LIMIT).forEach((item, index) => {
    lines.push(`${index + 1}. ${safeSampleText(item.label)}（${item.time}）`);
  });

  lines.push(`倒计时预设：${center.countdownPresets.length} 个`);
  center.countdownPresets.slice(0, COUNTDOWN_SAMPLE_LIMIT).forEach((item, index) => {
    lines.push(`${index + 1}. ${safeSampleText(item.label)}（${formatCountdown(item.seconds)}）`);
  });

  lines.push(`世界时钟：${center.worldClocks.length} 个`);
  center.worldClocks.slice(0, CLOCK_SAMPLE_LIMIT).forEach((item, index) => {
    lines.push(`${index + 1}. ${safeSampleText(item.label, 40)}（${item.timeZone}）`);
  });

  return {
    kind: 'timecenter',
    label: '已探测时间中心页',
    promptContext: truncateText(lines.join('\n'), MAX_TIMECENTER_CONTEXT_CHARS),
  };
}

export function getAssistantPageContext(): AssistantPageContext {
  const activeView = useUIStore.getState().activeView;
  if (activeView === 'video') return buildVideoContext(useVideoStore.getState().currentVideo);
  if (activeView === 'mdnotes') return buildMdNotesContext();
  if (activeView === 'notes') return buildNotesContext();
  if (activeView === 'interview') return buildInterviewContext();
  if (activeView === 'todo') return buildTodoContext();
  if (activeView === 'calendar' || activeView === 'calendar2') return buildCalendarContext(activeView);
  if (activeView === 'pomodoro') return buildPomodoroContext();
  if (activeView === 'timecenter') return buildTimeCenterContext();
  const pageLabel = VIEW_LABELS[activeView] ?? activeView;
  return {
    kind: 'none',
    label: `当前页面：${pageLabel}（无专属结构化上下文）`,
    promptContext: `当前页面：${pageLabel}\n该页面尚未接入专属结构化内容，只能确认页面名称；不要猜测页面里的具体数据。`,
  };
}

