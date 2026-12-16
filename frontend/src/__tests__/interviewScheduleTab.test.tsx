import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { InterviewScheduleTab } from '../components/interview/InterviewScheduleTab';
import * as scheduleApi from '../lib/interviewScheduleApi';
import * as interviewApi from '../lib/interviewApi';
import { useScheduleStore } from '../stores/scheduleStore';
import type { InterviewSchedule, InterviewReview } from '../lib/interviewScheduleApi';

vi.mock('../lib/interviewScheduleApi', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/interviewScheduleApi')>();
  return {
    ...actual,
    fetchInterviewSchedules: vi.fn(),
    createInterviewSchedule: vi.fn(),
    updateInterviewSchedule: vi.fn(),
    deleteInterviewSchedule: vi.fn(),
    saveInterviewReview: vi.fn(),
    syncInterviewScheduleCalendar: vi.fn(),
  };
});

vi.mock('../lib/interviewApi', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/interviewApi')>();
  return {
    ...actual,
    fetchLatestInterviewPlanJob: vi.fn(),
  };
});

const mockedFetch = vi.mocked(scheduleApi.fetchInterviewSchedules);
const mockedCreate = vi.mocked(scheduleApi.createInterviewSchedule);
const mockedUpdate = vi.mocked(scheduleApi.updateInterviewSchedule);
const mockedDelete = vi.mocked(scheduleApi.deleteInterviewSchedule);
const mockedSaveReview = vi.mocked(scheduleApi.saveInterviewReview);
const mockedLatestJd = vi.mocked(interviewApi.fetchLatestInterviewPlanJob);
const mockLoadItems = vi.fn(async () => undefined);

function makeSchedule(overrides: Partial<InterviewSchedule> = {}): InterviewSchedule {
  return {
    id: 'sched-1',
    company: '示例智能科技',
    role: 'AI Agent FDE 工程师',
    salary: '25-35K',
    jdText: '负责制造业客户现场 Agent 交付，要求熟悉 Python、FastAPI、RAG。',
    jdJobId: null,
    roundType: 'first',
    roundLabel: '一面',
    roundNote: '技术面',
    hasSeniorLeader: true,
    hasBoss: false,
    interviewerNames: '王工',
    meetingMode: 'video',
    meetingModeLabel: '视频面试',
    location: '腾讯会议',
    scheduledAt: '2026-12-20T14:00:00',
    durationMinutes: 60,
    endsAt: '2026-12-20T15:00:00',
    status: 'scheduled',
    statusLabel: '待面试',
    calendarItemId: 'cal-1',
    calendarLinked: true,
    notes: '带作品集',
    isPast: false,
    needsReview: false,
    review: null,
    createdAt: '2026-12-16T10:00:00',
    updatedAt: '2026-12-16T10:00:00',
    ...overrides,
  };
}

function makeReview(overrides: Partial<InterviewReview> = {}): InterviewReview {
  return {
    id: 'review-1',
    scheduleId: 'sched-1',
    result: 'passed',
    resultLabel: '通过',
    overallRating: 4,
    difficultyRating: 3,
    questionsAsked: 'Agent 如何做幂等？',
    wentWell: '项目指标讲清楚了',
    wentPoorly: '成本估算不够细',
    interviewerFeedback: '下一轮看团队协作',
    nextActions: '补一版成本模型',
    followUpAt: '2026-12-22T10:00:00',
    createdAt: '2026-12-20T16:00:00',
    updatedAt: '2026-12-20T16:00:00',
    ...overrides,
  };
}

async function flush(times = 6) {
  for (let i = 0; i < times; i += 1) {
    await act(async () => {
      await Promise.resolve();
    });
  }
}

describe('面试安排与复盘助手', () => {
  beforeEach(() => {
    mockLoadItems.mockClear();
    mockedFetch.mockReset();
    mockedCreate.mockReset();
    mockedUpdate.mockReset();
    mockedDelete.mockReset();
    mockedSaveReview.mockReset();
    mockedLatestJd.mockReset();
    mockedFetch.mockResolvedValue([]);
    mockedLatestJd.mockResolvedValue({ job: null } as never);
    useScheduleStore.setState({ loadItems: mockLoadItems });
    localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    localStorage.clear();
  });

  it('展示安排列表与筛选，并能取消安排同步周历状态', async () => {
    const scheduled = makeSchedule();
    const cancelled = makeSchedule({
      id: 'sched-1',
      status: 'cancelled',
      statusLabel: '已取消',
      calendarLinked: false,
    });
    mockedFetch.mockResolvedValue([scheduled]);
    mockedUpdate.mockResolvedValue(cancelled);

    render(<InterviewScheduleTab />);
    await flush();

    expect(screen.getByText('示例智能科技')).toBeTruthy();
    expect(screen.getByText('AI Agent FDE 工程师')).toBeTruthy();
    expect(screen.getByText('一面')).toBeTruthy();
    expect(screen.getByText('高层领导')).toBeTruthy();
    expect(screen.getByText('已同步周历')).toBeTruthy();
    expect(screen.getAllByText('待面试').length).toBeGreaterThanOrEqual(2);

    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    await flush();

    expect(mockedUpdate).toHaveBeenCalledWith('sched-1', { status: 'cancelled' });
    expect(mockLoadItems).toHaveBeenCalledTimes(1);
    expect(screen.getAllByText('已取消').length).toBeGreaterThan(0);
    expect(screen.getByText('已从周历移除')).toBeTruthy();
    expect(screen.getByRole('button', { name: /恢复/ })).toBeTruthy();
    expect(screen.getByText(/已取消安排，并从周历移除对应时间块/)).toBeTruthy();
  });

  it('新建安排支持读取最近生成的 JD 并补全公司/岗位/薪资，保存后刷新周历', async () => {
    localStorage.setItem(
      'p2.interview.plan.v1',
      JSON.stringify({ company: '制造业客户 A', role: 'FDE 交付工程师', salary: '28-36K' }),
    );
    mockedLatestJd.mockResolvedValue({
      job: {
        id: 'job-jd-20261216',
        kind: 'jd',
        status: 'done',
        stage: 'done',
        error: '',
        attempts: 1,
        createdAt: '2026-12-16T10:00:00',
        startedAt: '2026-12-16T10:00:01',
        finishedAt: '2026-12-16T10:01:00',
        result: {
          jd: '# 岗位 JD\n负责制造业 Agent 交付与客户现场 FDE。',
          sources: [],
          webSearch: { used: false, provider: '', queries: [], sourceCount: 0, error: '' },
        },
      },
    } as never);
    const created = makeSchedule({
      id: 'sched-new',
      company: '制造业客户 A',
      role: 'FDE 交付工程师',
      salary: '28-36K',
      roundType: 'second',
      roundLabel: '二面',
      hasSeniorLeader: true,
      hasBoss: true,
      jdText: '# 岗位 JD\n负责制造业 Agent 交付与客户现场 FDE。',
      jdJobId: 'job-jd-20261216',
      calendarItemId: 'cal-new',
    });
    mockedCreate.mockResolvedValue(created);

    render(<InterviewScheduleTab />);
    await flush();
    expect(screen.getByText('还没有面试安排')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '新建面试安排' }));
    await flush();

    fireEvent.click(screen.getByRole('button', { name: /读取最近生成的 JD/ }));
    await flush();

    expect(mockedLatestJd).toHaveBeenCalledWith('jd');
    expect((screen.getByLabelText(/^公司/) as HTMLInputElement).value).toBe('制造业客户 A');
    expect((screen.getByLabelText(/^岗位/) as HTMLInputElement).value).toBe('FDE 交付工程师');
    expect((screen.getByLabelText(/^薪资/) as HTMLInputElement).value).toBe('28-36K');
    expect((screen.getByPlaceholderText(/粘贴岗位 JD/) as HTMLTextAreaElement).value).toContain('负责制造业 Agent 交付');
    expect(screen.getByText(/已关联 AI JD 任务 #job-jd-2/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText(/^面试轮次/), { target: { value: 'second' } });
    fireEvent.click(screen.getByLabelText('高层领导出席'));
    fireEvent.click(screen.getByLabelText('老板出席'));
    fireEvent.click(screen.getByRole('button', { name: /保存并同步周历/ }));
    await flush();

    expect(mockedCreate).toHaveBeenCalledTimes(1);
    const payload = mockedCreate.mock.calls[0][0];
    expect(payload.company).toBe('制造业客户 A');
    expect(payload.role).toBe('FDE 交付工程师');
    expect(payload.roundType).toBe('second');
    expect(payload.hasSeniorLeader).toBe(true);
    expect(payload.hasBoss).toBe(true);
    expect(payload.jdJobId).toBe('job-jd-20261216');
    expect(payload.jdText).toContain('负责制造业 Agent 交付');
    expect(payload.scheduledAt).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:00$/);
    expect(mockLoadItems).toHaveBeenCalledTimes(1);
    expect(screen.getByText('制造业客户 A')).toBeTruthy();
    expect(screen.getByText(/面试安排已创建，已同步到周历/)).toBeTruthy();
  });

  it('写复盘后标记完成，并支持一键预填下一轮', async () => {
    const due = makeSchedule({ isPast: true, needsReview: true });
    const reviewed = makeSchedule({
      status: 'completed',
      statusLabel: '已完成',
      isPast: false,
      needsReview: false,
      review: makeReview(),
    });
    mockedFetch.mockResolvedValue([due]);
    mockedSaveReview.mockResolvedValue(reviewed);

    render(<InterviewScheduleTab />);
    await flush();

    expect(screen.getByRole('button', { name: /补写复盘/ })).toBeTruthy();
    expect(screen.getAllByText(/视频面试/).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: /补写复盘/ }));
    await flush();

    fireEvent.click(screen.getByRole('radio', { name: '通过' }));
    fireEvent.change(screen.getByLabelText('被问到的问题'), {
      target: { value: 'Agent 如何做幂等？\nRAG 召回怎么评估？' },
    });
    fireEvent.click(screen.getByRole('button', { name: '综合表现 4 星' }));
    fireEvent.click(screen.getByRole('button', { name: /保存复盘/ }));
    await flush();

    expect(mockedSaveReview).toHaveBeenCalledWith(
      'sched-1',
      expect.objectContaining({
        result: 'passed',
        overallRating: 4,
        questionsAsked: 'Agent 如何做幂等？\nRAG 召回怎么评估？',
      }),
    );
    expect(mockLoadItems).toHaveBeenCalledTimes(1);
    expect(screen.getByText('复盘记录')).toBeTruthy();
    expect(screen.getByText('通过')).toBeTruthy();
    expect(screen.getByText(/Agent 如何做幂等/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /安排下一轮/ }));
    await flush();
    expect(screen.getByText('安排下一轮面试')).toBeTruthy();
    expect((screen.getByLabelText(/^公司/) as HTMLInputElement).value).toBe('示例智能科技');
    expect((screen.getByLabelText(/^面试轮次/) as HTMLSelectElement).value).toBe('second');
    expect((screen.getByPlaceholderText(/粘贴岗位 JD/) as HTMLTextAreaElement).value).toContain('负责制造业客户现场 Agent 交付');
  });
});