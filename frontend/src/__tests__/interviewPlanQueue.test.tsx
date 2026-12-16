import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { InterviewPlanTab } from '../components/interview/InterviewPlanTab';
import * as interviewApi from '../lib/interviewApi';
import type { InterviewPlan, GeneratedInterviewJD } from '../data/interview/types';

vi.mock('../lib/interviewApi', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/interviewApi')>();
  return {
    ...actual,
    submitInterviewPlanJob: vi.fn(),
    submitInterviewJDJob: vi.fn(),
    fetchInterviewPlanJob: vi.fn(),
    fetchLatestInterviewPlanJob: vi.fn(),
  };
});

const samplePlan: InterviewPlan = {
  title: '队列恢复测试计划',
  generatedAt: '2026-12-16T12:00:00+08:00',
  company: '示例公司',
  role: 'AI Agent 开发工程师',
  salary: '20-30K',
  durationMinutes: 120,
  targetQuestionCount: 1,
  styleLabels: ['场景题'],
  candidateSummary: '',
  jobSummary: '',
  strategy: '',
  competencyWeights: [],
  timeline: [],
  questions: [
    {
      order: 1,
      type: 'scenario',
      typeLabel: '场景题',
      difficulty: '中档',
      minutes: 5,
      question: '请设计一个刷新不丢任务的队列方案',
      why: '',
      assess: [],
      followUps: [],
      answerOutline: [],
    },
  ],
  resumeRisks: [],
  tips: [],
  closingQuestions: [],
  sources: [],
  webSearch: { used: true, provider: '测试搜索', queries: [], sourceCount: 0, error: '' },
  bankReferences: [],
  bankCitedCount: 0,
  bankTotal: 0,
  provider: 'local',
  model: 'qwen4-test',
  latencyMs: 1000,
};

function makePlanJob(
  overrides: Partial<interviewApi.InterviewPlanJob<InterviewPlan>> = {},
): interviewApi.InterviewPlanJob<InterviewPlan> {
  return {
    id: 'job-plan-12345678',
    kind: 'plan',
    status: 'queued',
    stage: 'queued',
    error: '',
    attempts: 0,
    createdAt: '2026-12-16T12:00:00+08:00',
    startedAt: null,
    finishedAt: null,
    result: null,
    ...overrides,
  };
}

function makeJdJob(
  overrides: Partial<interviewApi.InterviewPlanJob<GeneratedInterviewJD>> = {},
): interviewApi.InterviewPlanJob<GeneratedInterviewJD> {
  return {
    id: 'job-jd-12345678',
    kind: 'jd',
    status: 'queued',
    stage: 'queued',
    error: '',
    attempts: 0,
    createdAt: '2026-12-16T12:00:00+08:00',
    startedAt: null,
    finishedAt: null,
    result: null,
    ...overrides,
  };
}

async function flush(times = 5) {
  for (let i = 0; i < times; i += 1) {
    await act(async () => {
      await Promise.resolve();
    });
  }
}

const mockedSubmitPlan = vi.mocked(interviewApi.submitInterviewPlanJob);
const mockedSubmitJd = vi.mocked(interviewApi.submitInterviewJDJob);
const mockedFetchJob = vi.mocked(interviewApi.fetchInterviewPlanJob);
const mockedLatest = vi.mocked(interviewApi.fetchLatestInterviewPlanJob);

describe('面试计划后台任务队列（刷新恢复 / 用户任务）', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    mockedSubmitPlan.mockReset();
    mockedSubmitJd.mockReset();
    mockedFetchJob.mockReset();
    mockedLatest.mockReset();
    localStorage.clear();
    mockedLatest.mockImplementation(async () => ({ job: null }) as never);
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    localStorage.clear();
  });

  it('提交后拿着 job id 轮询：阶段推进到 done 再渲染计划', async () => {
    mockedSubmitPlan.mockResolvedValue(makePlanJob());
    mockedFetchJob
      .mockResolvedValueOnce(
        makePlanJob({ status: 'running', stage: 'bank', startedAt: '2026-12-16T12:00:01+08:00' }),
      )
      .mockResolvedValueOnce(
        makePlanJob({
          status: 'done',
          stage: 'done',
          result: samplePlan,
          finishedAt: '2026-12-16T12:05:00+08:00',
        }),
      );

    render(<InterviewPlanTab />);
    await flush();

    fireEvent.click(screen.getByRole('button', { name: /生成模拟面试计划/ }));
    await flush();

    expect(mockedSubmitPlan).toHaveBeenCalledTimes(1);
    expect(screen.getByText('正在编排你的模拟面试计划')).toBeTruthy();
    expect(screen.getByText(/后台队列任务 job-plan/)).toBeTruthy();

    // 第一次轮询立即返回 running/bank：页面显示当前阶段，并继续排下一轮
    await flush();
    expect(screen.getByText(/② 检索个人题库参考题/)).toBeTruthy();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    await flush();

    expect(screen.getByText('队列恢复测试计划')).toBeTruthy();
    expect(screen.getByText(/面试计划已生成/)).toBeTruthy();
    expect(screen.queryByText('正在编排你的模拟面试计划')).toBeNull();
    expect(mockedFetchJob).toHaveBeenCalledWith('job-plan-12345678');
  });

  it('刷新后按当前用户恢复进行中的任务并继续轮询到结果', async () => {
    const active = makePlanJob({
      id: 'job-recover-12345678',
      status: 'running',
      stage: 'generating',
      attempts: 1,
      startedAt: '2026-12-16T12:00:01+08:00',
    });
    mockedLatest.mockImplementation(async (kind) => {
      if (kind === 'plan') return { job: active } as never;
      return { job: null } as never;
    });
    mockedFetchJob
      .mockResolvedValueOnce(
        makePlanJob({ id: 'job-recover-12345678', status: 'running', stage: 'generating', attempts: 1 }),
      )
      .mockResolvedValueOnce(
        makePlanJob({
          id: 'job-recover-12345678',
          status: 'done',
          stage: 'done',
          result: samplePlan,
          attempts: 1,
        }),
      );

    render(<InterviewPlanTab />);
    await flush();

    // 没点任何按钮：从 latest 接口恢复出生成中状态与任务 id
    expect(screen.getByText('正在编排你的模拟面试计划')).toBeTruthy();
    expect(screen.getByText(/后台队列任务 job-reco/)).toBeTruthy();
    expect(screen.getByText(/③ 本地 LLM 正在生成结构化题目/)).toBeTruthy();
    const generatingButton = screen.getByRole('button', { name: /正在生成面试计划/ }) as HTMLButtonElement;
    expect(generatingButton.disabled).toBe(true);
    // 只查了当前用户的 plan / jd 最新任务
    expect(mockedLatest).toHaveBeenCalledWith('plan');
    expect(mockedLatest).toHaveBeenCalledWith('jd');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    await flush();

    expect(screen.getByText('队列恢复测试计划')).toBeTruthy();
    expect(screen.queryByText('正在编排你的模拟面试计划')).toBeNull();
    expect(mockedSubmitPlan).not.toHaveBeenCalled();
  });

  it('生成中轮询到 progressText 时先展示模型实时输出预览，完成后收起', async () => {
    const partial = '{"title":"120 分钟计划","questions":[{"question":"第 1 题：讲讲 P2 后台任务队列"';
    const active = makePlanJob({
      id: 'job-stream-12345678',
      status: 'running',
      stage: 'generating',
      attempts: 1,
      progressText: partial,
      startedAt: '2026-12-16T12:00:01+08:00',
    });
    mockedLatest.mockImplementation(async (kind) => {
      if (kind === 'plan') return { job: active } as never;
      return { job: null } as never;
    });
    mockedFetchJob
      .mockResolvedValueOnce(active)
      .mockResolvedValueOnce(
        makePlanJob({
          id: 'job-stream-12345678',
          status: 'done',
          stage: 'done',
          result: samplePlan,
          progressText: '',
          attempts: 1,
        }),
      );

    render(<InterviewPlanTab />);
    await flush();

    const preview = screen.getByTestId('interview-plan-stream-preview');
    expect(preview).toBeTruthy();
    expect(screen.getByText('模型实时输出')).toBeTruthy();
    expect(screen.getByText(`已输出 ${partial.length.toLocaleString()} 字符`)).toBeTruthy();
    expect(preview.textContent).toContain('第 1 题：讲讲 P2 后台任务队列');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    await flush();

    expect(screen.getByText('队列恢复测试计划')).toBeTruthy();
    expect(screen.queryByTestId('interview-plan-stream-preview')).toBeNull();
  });

  it('任务失败时显示错误并恢复生成按钮，不再持有生成中状态', async () => {
    mockedSubmitPlan.mockResolvedValue(makePlanJob({ id: 'job-fail-12345678' }));
    mockedFetchJob.mockResolvedValue(
      makePlanJob({
        id: 'job-fail-12345678',
        status: 'failed',
        stage: 'failed',
        error: '面试计划生成服务暂时不可用：local: Request timed out.',
        attempts: 2,
      }),
    );

    render(<InterviewPlanTab />);
    await flush();
    fireEvent.click(screen.getByRole('button', { name: /生成模拟面试计划/ }));
    await flush();
    await flush();

    expect(screen.getByText(/local: Request timed out/)).toBeTruthy();
    expect(screen.queryByText('正在编排你的模拟面试计划')).toBeNull();
    const retryButton = screen.getByRole('button', { name: /生成模拟面试计划/ }) as HTMLButtonElement;
    expect(retryButton.disabled).toBe(false);
  });

  it('重复提交命中已有活跃任务时提示恢复进度、不重复扣额度', async () => {
    mockedSubmitPlan.mockResolvedValue(
      makePlanJob({
        id: 'job-dedupe-12345678',
        status: 'queued',
        deduped: true,
      }),
    );
    mockedFetchJob.mockResolvedValue(
      makePlanJob({ id: 'job-dedupe-12345678', status: 'running', stage: 'web_search' }),
    );

    render(<InterviewPlanTab />);
    await flush();
    fireEvent.click(screen.getByRole('button', { name: /生成模拟面试计划/ }));
    await flush();

    expect(screen.getByText(/不会重复扣额度/)).toBeTruthy();
    expect(screen.getByText(/后台队列任务 job-dedu/)).toBeTruthy();
  });

  it('JD 任务刷新后也能恢复：done 结果回填 JD 输入框', async () => {
    const jdResult: GeneratedInterviewJD = {
      jd: '这是后台队列生成的 JD：负责 AI Agent 全栈开发，要求 Python / FastAPI / Redis。',
      sources: [],
      webSearch: { used: false, provider: '', queries: [], sourceCount: 0, error: '' },
    };
    mockedLatest.mockImplementation(async (kind) => {
      if (kind === 'jd') {
        return {
          job: makeJdJob({
            id: 'job-jd-done-12345678',
            status: 'done',
            stage: 'done',
            result: jdResult,
          }),
        } as never;
      }
      return { job: null } as never;
    });

    const { container } = render(<InterviewPlanTab />);
    await flush();

    const jdBox = container.querySelector('textarea.ip-textarea-jd') as HTMLTextAreaElement;
    expect(jdBox.value).toBe(jdResult.jd);
    expect(screen.getByText(/JD 已生成/)).toBeTruthy();
    expect(mockedSubmitJd).not.toHaveBeenCalled();
  });
});