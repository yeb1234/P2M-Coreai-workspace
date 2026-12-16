import { beforeEach, describe, expect, it } from 'vitest';
import {
  useCalendarStore,
  useInterviewContextStore,
  usePomodoroStore,
  useScheduleStore,
  useTimeCenterStore,
  useUIStore,
} from '../stores';
import {
  filterSensitiveRecord,
  getAssistantPageContext,
  redactSensitiveText,
} from '../lib/assistantPageContext';
import { toISODateTimeString, toLocalDateString } from '../lib/date';
import type { ScheduleItem } from '../types';

function makeItem(overrides: Partial<ScheduleItem> & { id: string; title: string }): ScheduleItem {
  const now = toISODateTimeString(new Date());
  return {
    type: 'todo',
    description: '',
    status: 'pending',
    priority: 'green',
    startAt: null,
    dueAt: null,
    reminderAt: null,
    pomodoroCount: 0,
    pomodoroRounds: 0,
    totalFocusMinutes: 0,
    completedAt: null,
    deletedAt: null,
    sortOrder: 0,
    createdAt: now,
    updatedAt: now,
    ...overrides,
  };
}

function resetStores() {
  useScheduleStore.setState({
    items: {},
    itemOrder: [],
    filter: { priority: null, status: 'all', searchQuery: '' },
  });
  useCalendarStore.setState({ selectedDate: null, events: {} });
  useTimeCenterStore.setState({ reminders: [], alarms: [], countdownPresets: [], worldClocks: [] });
  usePomodoroStore.setState({
    timer: {
      status: 'idle',
      phase: 'work',
      timeRemaining: 0,
      sessionsCompleted: 0,
      currentSessionId: null,
      linkedTodoId: null,
    },
    sessions: {},
  });
  useInterviewContextStore.setState({
    tab: 'all',
    activeQuestion: null,
    activeArticle: null,
    bookLocation: null,
    projectGroups: null,
    planDraft: null,
    planContext: null,
  });
}

beforeEach(() => {
  resetStores();
});

describe('敏感字段过滤', () => {
  it('剔除 apiKey/secret/token/password 等疑似密钥字段，保留普通字段', () => {
    const safe = filterSensitiveRecord({
      title: '周报',
      url: 'https://example.com',
      apiKey: 'sk-abc123',
      secret: 'top-secret',
      accessToken: 'tok-999',
      password: 'hunter2',
      nested: { apiKey: 'x' },
    });
    expect(safe.title).toBe('周报');
    expect(safe.url).toBe('https://example.com');
    expect(safe).not.toHaveProperty('apiKey');
    expect(safe).not.toHaveProperty('secret');
    expect(safe).not.toHaveProperty('accessToken');
    expect(safe).not.toHaveProperty('password');
    expect(JSON.stringify(safe)).not.toContain('sk-abc123');
    expect(JSON.stringify(safe)).not.toContain('top-secret');
  });

  it('redactSensitiveText 打码自由文本里夹带的密钥对', () => {
    const leaked = '备注 apiKey=sk-leak-123456，另有 "secret": "yyy-secret-value" 结尾';
    const redacted = redactSensitiveText(leaked);
    expect(redacted).not.toContain('sk-leak-123456');
    expect(redacted).not.toContain('yyy-secret-value');
    expect(redacted).toContain('[已隐藏]');
  });
});

describe('Todo 页面上下文', () => {
  it('无数据时返回空清单上下文，不崩溃', () => {
    useUIStore.setState({ activeView: 'todo' });
    const ctx = getAssistantPageContext();
    expect(ctx.kind).toBe('todo');
    expect(ctx.promptContext).toContain('当前页面：待办事项');
    expect(ctx.promptContext).toContain('当前筛选下没有可见待办');
  });

  it('汇总今日/进行中/逾期数量，并只放前 5 条样本标题', () => {
    const today = toLocalDateString(new Date());
    const yesterday = toLocalDateTimeString(new Date(Date.now() - 86_400_000));
    const items: ScheduleItem[] = [
      makeItem({ id: 'overdue-1', title: '逾期任务', status: 'pending', dueAt: yesterday, startAt: yesterday }),
      makeItem({ id: 'doing-1', title: '进行中任务', status: 'in_progress' }),
      makeItem({ id: 'today-1', title: '今日到期任务', dueAt: `${today}T10:00:00`, startAt: `${today}T09:00:00` }),
      ...Array.from({ length: 6 }, (_, i) =>
        makeItem({ id: `sample-${i}`, title: `普通待办 ${i + 1}` }),
      ),
    ];
    useScheduleStore.setState({ items: Object.fromEntries(items.map((i) => [i.id, i])), itemOrder: items.map((i) => i.id) });
    useUIStore.setState({ activeView: 'todo' });

    const ctx = getAssistantPageContext();
    expect(ctx.promptContext).toContain('已逾期：1 条');
    expect(ctx.promptContext).toContain('进行中：1 条');
    // 6 条普通待办只展示前 5 条，第 6 条标题不进提示词。
    expect(ctx.promptContext).toContain('普通待办 1');
    expect(ctx.promptContext).not.toContain('普通待办 6');
  });

  it('超长标题被截断，且文本里夹带的密钥被打码', () => {
    const longTitle = '超长任务标题'.repeat(40); // 120 字以上
    const leakedTitle = `带密钥的任务 apiKey=sk-should-not-leak-0001`;
    useScheduleStore.setState({
      items: {
        'long-1': makeItem({ id: 'long-1', title: longTitle }),
        'leak-1': makeItem({ id: 'leak-1', title: leakedTitle }),
      },
      itemOrder: ['long-1', 'leak-1'],
    });
    useUIStore.setState({ activeView: 'todo' });

    const ctx = getAssistantPageContext();
    expect(ctx.promptContext).toContain('[已截断');
    expect(ctx.promptContext).not.toContain('sk-should-not-leak-0001');
  });
});

describe('Calendar 页面上下文', () => {
  it('汇总当日条目并给出前 5 条安排标题', () => {
    const today = toLocalDateString(new Date());
    const items: ScheduleItem[] = [
      makeItem({
        id: 'evt-1',
        type: 'event',
        title: '团队周会',
        startAt: `${today}T14:00:00`,
        dueAt: `${today}T15:00:00`,
      }),
      makeItem({
        id: 'evt-2',
        type: 'event',
        title: '一对一沟通',
        startAt: `${today}T16:00:00`,
        dueAt: `${today}T16:30:00`,
      }),
    ];
    useScheduleStore.setState({ items: Object.fromEntries(items.map((i) => [i.id, i])) });
    useCalendarStore.setState({ selectedDate: today });
    useUIStore.setState({ activeView: 'calendar' });

    const ctx = getAssistantPageContext();
    expect(ctx.kind).toBe('calendar');
    expect(ctx.promptContext).toContain('当日条目：2 条');
    expect(ctx.promptContext).toContain('团队周会');
    expect(ctx.promptContext).toContain('一对一沟通');
  });

  it('周历视图额外汇总本周条目', () => {
    const today = toLocalDateString(new Date());
    useScheduleStore.setState({
      items: {
        'evt-1': makeItem({
          id: 'evt-1',
          type: 'event',
          title: '本周评审',
          startAt: `${today}T10:00:00`,
          dueAt: `${today}T11:00:00`,
        }),
      },
    });
    useCalendarStore.setState({ selectedDate: today });
    useUIStore.setState({ activeView: 'calendar2' });

    const ctx = getAssistantPageContext();
    expect(ctx.promptContext).toContain('周历');
    expect(ctx.promptContext).toContain('本周条目：1 条');
    expect(ctx.promptContext).toContain('本周评审');
  });
});

describe('Pomodoro 页面上下文', () => {
  it('给出当前阶段、剩余时间、关联待办与今日专注统计', () => {
    const today = toISODateTimeString(new Date());
    useScheduleStore.setState({
      items: {
        'todo-1': makeItem({ id: 'todo-1', title: '写面试题解析' }),
      },
    });
    usePomodoroStore.setState({
      timer: {
        status: 'running',
        phase: 'work',
        timeRemaining: 1234,
        sessionsCompleted: 1,
        currentSessionId: 's-1',
        linkedTodoId: 'todo-1',
      },
      sessions: {
        's-done': {
          id: 's-done',
          todoId: null,
          phase: 'work',
          plannedDuration: 25,
          actualDuration: 25,
          completed: true,
          startTime: today,
          endTime: today,
          calendarEventId: null,
        },
      },
    });
    useUIStore.setState({ activeView: 'pomodoro' });

    const ctx = getAssistantPageContext();
    expect(ctx.kind).toBe('pomodoro');
    expect(ctx.promptContext).toContain('当前阶段：专注');
    expect(ctx.promptContext).toContain('剩余时间：20:34');
    expect(ctx.promptContext).toContain('关联待办：写面试题解析');
    expect(ctx.promptContext).toContain('今日专注：1 个番茄 / 25 分钟');
  });

  it('空闲时只说明未在计时，不编造阶段', () => {
    useUIStore.setState({ activeView: 'pomodoro' });
    const ctx = getAssistantPageContext();
    expect(ctx.promptContext).toContain('当前未在计时');
    expect(ctx.promptContext).not.toContain('剩余时间：');
  });
});

describe('TimeCenter 页面上下文', () => {
  it('汇总活动提醒、闹钟、倒计时预设与世界时钟的可见项', () => {
    useTimeCenterStore.setState({
      reminders: [
        { id: 'r-1', title: '取快递', remindAt: toISODateTimeString(new Date()), enabled: true, triggeredAt: null, source: 'manual', todoId: null, createdAt: toISODateTimeString(new Date()) },
      ],
      alarms: [{ id: 'a-1', label: '早起闹钟', time: '07:30', enabled: true, lastTriggeredDate: null, createdAt: toISODateTimeString(new Date()) }],
      countdownPresets: [{ id: 'c-1', label: '泡茶', seconds: 180 }],
      worldClocks: [{ id: 'w-1', label: '东京', timeZone: 'Asia/Tokyo' }],
    });
    useUIStore.setState({ activeView: 'timecenter' });

    const ctx = getAssistantPageContext();
    expect(ctx.kind).toBe('timecenter');
    expect(ctx.promptContext).toContain('活动提醒：1 条');
    expect(ctx.promptContext).toContain('取快递');
    expect(ctx.promptContext).toContain('早起闹钟');
    expect(ctx.promptContext).toContain('泡茶');
    expect(ctx.promptContext).toContain('Asia/Tokyo');
  });
});

describe('Interview AI 计划页上下文', () => {
  it('把当前薪资、JD 和简历摘要交给面试助手', () => {
    useUIStore.setState({ activeView: 'interview' });
    useInterviewContextStore.setState({
      tab: 'plan',
      planDraft: {
        company: '测试公司',
        role: 'AI Agent 开发',
        salary: '20-30K',
        durationMinutes: 45,
        styles: ['scenario', 'project'],
        jdExcerpt: '负责 Agent 工具调用、RAG 与评测体系。',
        resumeExcerpt: '做过 P12 Harness 研发中台与证据链。',
        hasPlan: false,
        updatedAt: 1,
      },
    });

    const ctx = getAssistantPageContext();
    expect(ctx.kind).toBe('interview');
    expect(ctx.promptContext).toContain('AI 面试计划');
    expect(ctx.promptContext).toContain('20-30K');
    expect(ctx.promptContext).toContain('Agent 工具调用');
    expect(ctx.promptContext).toContain('P12 Harness');
  });

  it('生成计划结果会带题目清单，能定位第二题而不是说没打开题目', () => {
    useUIStore.setState({ activeView: 'interview' });
    useInterviewContextStore.setState({
      tab: 'plan',
      planDraft: null,
      planContext: {
        title: '测试公司 AI Agent 模拟面试计划',
        company: '测试公司',
        role: 'AI Agent 开发',
        salary: '20-30K',
        durationMinutes: 45,
        generatedAt: '2026-12-16 16:00',
        questions: [
          {
            order: 1,
            typeLabel: '项目追问',
            difficulty: '高级',
            minutes: 6,
            question: 'P12 的 S1–S8 闸门怎么保证证据链？',
            why: '确认项目真实实现',
            assess: ['状态机', '证据链'],
            followUps: ['如果模型乱改代码怎么办？'],
            referenceAnswer: '闸门按段位推进，未通过证据不放行。',
            answerOutline: ['先讲闸门'],
            bankQuestionId: 'X-PROJ-01',
          },
          {
            order: 2,
            typeLabel: '项目追问',
            difficulty: '高级',
            minutes: 5,
            question: 'P12 多 Agent 交叉评审为什么不做单 Agent 自审？',
            why: '确认多 Agent 设计动机',
            assess: ['职责隔离', '误报处理'],
            followUps: ['成本怎么控制？'],
            referenceAnswer: '单 Agent 自审容易自我确认，交叉评审用不同角色检查证据。',
            answerOutline: ['说明自审局限', '说明交叉评审'],
          },
        ],
        updatedAt: 1,
      },
    });

    const ctx = getAssistantPageContext();
    expect(ctx.kind).toBe('interview');
    expect(ctx.label).toContain('共 2 题');
    expect(ctx.promptContext).toContain('[当前生成计划题目清单');
    expect(ctx.promptContext).toContain('第2题｜项目追问');
    expect(ctx.promptContext).toContain('P12 多 Agent 交叉评审为什么不做单 Agent 自审？');
    expect(ctx.promptContext).toContain('不要反问是哪道题');
    expect(ctx.promptContext).not.toContain('当前没有打开具体题目');
  });
});

// 本地时区日期兜底：把 Date 转成本地 YYYY-MM-DD HH:mm 字符串。
function toLocalDateTimeString(date: Date): string {
  return toISODateTimeString(date);
}
