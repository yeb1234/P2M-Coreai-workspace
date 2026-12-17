import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { InterviewPlanTab } from '../components/interview/InterviewPlanTab';
import { useInterviewContextStore } from '../stores';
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
    fetchInterviewPlanHistory: vi.fn(),
    fetchInterviewPlanJobLogs: vi.fn(),
    deleteInterviewPlanJob: vi.fn(),
    fetchInterviewArchives: vi.fn(),
    fetchInterviewArchive: vi.fn(),
    saveInterviewArchive: vi.fn(),
    deleteInterviewArchive: vi.fn(),
    addInterviewQuestion: vi.fn(),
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
const mockedHistory = vi.mocked(interviewApi.fetchInterviewPlanHistory);
const mockedJobLogs = vi.mocked(interviewApi.fetchInterviewPlanJobLogs);
const mockedDeleteJob = vi.mocked(interviewApi.deleteInterviewPlanJob);
const mockedArchives = vi.mocked(interviewApi.fetchInterviewArchives);
const mockedArchiveDetail = vi.mocked(interviewApi.fetchInterviewArchive);
const mockedSaveArchive = vi.mocked(interviewApi.saveInterviewArchive);
const mockedDeleteArchive = vi.mocked(interviewApi.deleteInterviewArchive);
const mockedAddQuestion = vi.mocked(interviewApi.addInterviewQuestion);

const emptyHistory = { items: [], total: 0, limit: 8, offset: 0 };
const emptyArchives = { items: [], total: 0, limit: 8, offset: 0 };

function makeArchiveItem(
  overrides: Partial<interviewApi.InterviewArchiveItem> = {},
): interviewApi.InterviewArchiveItem {
  return {
    id: 'arc-1',
    kind: 'jd',
    kindLabel: 'JD 档案',
    title: '示例公司 · AI Agent 开发工程师 JD',
    company: '示例公司',
    role: 'AI Agent 开发工程师',
    salary: '20-30K',
    summary: '负责企业级 Agent 落地',
    questionCount: 0,
    sourceJobId: null,
    createdAt: '2026-12-16T18:30:00+08:00',
    updatedAt: '2026-12-16T18:30:00+08:00',
    ...overrides,
  };
}

function makeHistoryItem(
  overrides: Partial<interviewApi.InterviewPlanHistoryItem> = {},
): interviewApi.InterviewPlanHistoryItem {
  return {
    id: 'job-plan-12345678',
    kind: 'plan',
    status: 'done',
    stage: 'done',
    error: '',
    attempts: 1,
    createdAt: '2026-12-16T12:00:00+08:00',
    startedAt: '2026-12-16T12:00:01+08:00',
    finishedAt: '2026-12-16T12:05:00+08:00',
    company: '示例公司',
    role: 'AI Agent 开发工程师',
    salary: '20-30K',
    durationMinutes: 120,
    questionCount: 1,
    title: '队列恢复测试计划',
    hasResult: true,
    ...overrides,
  };
}

describe('面试计划后台任务队列（刷新恢复 / 用户任务）', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    mockedSubmitPlan.mockReset();
    mockedSubmitJd.mockReset();
    mockedFetchJob.mockReset();
    mockedLatest.mockReset();
    mockedHistory.mockReset();
    mockedJobLogs.mockReset();
    mockedDeleteJob.mockReset();
    mockedArchives.mockReset();
    mockedArchiveDetail.mockReset();
    mockedSaveArchive.mockReset();
    mockedDeleteArchive.mockReset();
    mockedAddQuestion.mockReset();
    localStorage.clear();
    mockedLatest.mockImplementation(async () => ({ job: null }) as never);
    mockedHistory.mockResolvedValue(emptyHistory);
    mockedJobLogs.mockResolvedValue({ jobId: '', items: [] });
    mockedDeleteJob.mockResolvedValue({ ok: true, deletedId: '' });
    mockedArchives.mockResolvedValue(emptyArchives);
    mockedDeleteArchive.mockResolvedValue({ ok: true, deletedId: '' });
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
    // 生成结果写入助手上下文，右侧助手才能定位“第二题”这类页面题目
    const planContext = useInterviewContextStore.getState().planContext;
    expect(planContext?.title).toBe('队列恢复测试计划');
    expect(planContext?.questions.length).toBe(1);
    expect(planContext?.questions[0]?.question).toBe('请设计一个刷新不丢任务的队列方案');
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
    expect(screen.getByText(/③ .*正在生成结构化题目/)).toBeTruthy();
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

  it('预览缓冲达到 24000 字时明确提示只是尾部预览，不误导为结果被截断', async () => {
    const active = makePlanJob({
      id: 'job-stream-cap-12345678',
      status: 'running',
      stage: 'generating',
      attempts: 1,
      progressText: 'A'.repeat(24000),
      startedAt: '2026-12-16T12:00:01+08:00',
    });
    mockedLatest.mockImplementation(async (kind) => {
      if (kind === 'plan') return { job: active } as never;
      return { job: null } as never;
    });
    mockedFetchJob.mockResolvedValue(active as never);

    render(<InterviewPlanTab />);
    await flush();

    const preview = screen.getByTestId('interview-plan-stream-preview');
    expect(screen.getByText('模型实时输出')).toBeTruthy();
    expect(screen.getByText('预览仅保留最近片段')).toBeTruthy();
    expect(screen.queryByText(/已输出 24,000 字符/)).toBeNull();
    expect(preview.textContent).toContain('服务端最多保留尾部 24,000 字缓存');
    expect(preview.textContent).toContain('不是结果截断');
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

  it('历史记录支持筛选、展开生成日志，并可确认删除已结束任务', async () => {
    const history = [
      makeHistoryItem({
        id: 'job-history-1',
        title: '历史计划 A',
        company: '历史公司',
      }),
      makeHistoryItem({
        id: 'job-history-2',
        kind: 'jd',
        status: 'failed',
        stage: 'failed',
        title: '',
        company: '失败公司',
        role: '后端工程师',
        durationMinutes: null,
        questionCount: 0,
        hasResult: false,
        error: 'local: Request timed out.',
        attempts: 2,
      }),
      makeHistoryItem({
        id: 'job-history-3',
        status: 'running',
        stage: 'generating',
        title: '生成中的计划',
        hasResult: false,
        attempts: 1,
      }),
    ];
    mockedHistory.mockResolvedValue({ items: history, total: 3, limit: 8, offset: 0 });
    mockedJobLogs.mockResolvedValue({
      jobId: 'job-history-1',
      items: [
        {
          id: 1,
          jobId: 'job-history-1',
          level: 'info',
          event: 'submitted',
          eventLabel: '提交任务',
          message: '已提交易试计划',
          detail: null,
          createdAt: '2026-12-16T12:00:00+08:00',
        },
        {
          id: 2,
          jobId: 'job-history-1',
          level: 'info',
          event: 'done',
          eventLabel: '生成完成',
          message: '生成完成：历史计划 A（共 1 题）',
          detail: null,
          createdAt: '2026-12-16T12:05:00+08:00',
        },
      ],
    });
    mockedDeleteJob.mockResolvedValue({ ok: true, deletedId: 'job-history-1' });

    render(<InterviewPlanTab />);
    await flush();

    expect(screen.getByText('生成历史')).toBeTruthy();
    // 历史记录默认收起，不把下方结果区挤走；展开后才渲染筛选与列表
    expect(screen.queryByText('历史计划 A')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /生成历史/ }));
    await flush();
    expect(screen.getByText('历史计划 A')).toBeTruthy();
    expect(screen.getByText('local: Request timed out.')).toBeTruthy();
    expect(screen.getByText(/共 3 条/)).toBeTruthy();

    // 切换类型与状态筛选会带对应参数重新请求第一页
    fireEvent.click(screen.getByRole('button', { name: 'JD 生成' }));
    await flush();
    expect(mockedHistory).toHaveBeenLastCalledWith(
      expect.objectContaining({ kind: 'jd', offset: 0, limit: 8 }),
    );
    fireEvent.change(screen.getByLabelText('按状态筛选历史记录'), { target: { value: 'failed' } });
    await flush();
    expect(mockedHistory).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: 'failed', offset: 0, limit: 8 }),
    );
    // 恢复全部筛选，便于后续断言
    fireEvent.click(screen.getByRole('button', { name: '全部' }));
    fireEvent.change(screen.getByLabelText('按状态筛选历史记录'), { target: { value: 'all' } });
    await flush();
    expect(screen.getByText('历史计划 A')).toBeTruthy();

    // 展开日志：按时间正序显示提交与完成事件
    const doneRow = screen.getByText('历史计划 A').closest('li') as HTMLLIElement;
    fireEvent.click(within(doneRow).getByRole('button', { name: /^日志$/ }));
    await flush();
    expect(mockedJobLogs).toHaveBeenCalledWith('job-history-1');
    expect(screen.getByText(/生成日志 · job-hist/)).toBeTruthy();
    expect(screen.getByText('提交任务')).toBeTruthy();
    expect(screen.getByText('生成完成')).toBeTruthy();
    expect(screen.getByText(/生成完成：历史计划 A/)).toBeTruthy();
    const activeRow = screen.getByText('生成中的计划').closest('li') as HTMLLIElement;
    expect((within(activeRow).getByRole('button', { name: /删除/ }) as HTMLButtonElement).disabled)
      .toBe(true);

    // 删除需要二次确认，确认后从列表移除
    fireEvent.click(within(doneRow).getByRole('button', { name: /删除/ }));
    expect(within(doneRow).getByText(/删除后不可恢复/)).toBeTruthy();
    expect(mockedDeleteJob).not.toHaveBeenCalled();
    fireEvent.click(within(doneRow).getByRole('button', { name: '确认删除' }));
    await flush();
    expect(mockedDeleteJob).toHaveBeenCalledWith('job-history-1');
    expect(screen.queryByText('历史计划 A')).toBeNull();
    expect(screen.getByText(/已删除这条历史记录/)).toBeTruthy();
    expect(screen.getByText(/共 2 条/)).toBeTruthy();
  });

  it('历史记录可查看已生成结果，并复用提交参数回填表单', async () => {
    const oldPlan = { ...samplePlan, title: '历史归档计划', company: '历史公司', role: '历史岗位' };
    mockedHistory.mockResolvedValue({
      items: [
        makeHistoryItem({
          id: 'job-old-plan',
          title: '历史归档计划',
          company: '历史公司',
          role: '历史岗位',
          salary: '18-25K',
          durationMinutes: 90,
        }),
      ],
      total: 1,
      limit: 8,
      offset: 0,
    });
    mockedFetchJob.mockResolvedValue(
      makePlanJob({
        id: 'job-old-plan',
        status: 'done',
        stage: 'done',
        result: oldPlan,
        payload: {
          company: '历史公司',
          role: '历史岗位',
          salary: '18-25K',
          jd: '这是历史归档的岗位 JD 内容，用于验证参数复用是否完整回填。',
          resume: '这是历史归档的简历内容，用于验证复用参数时简历也能回填到输入框。',
          duration_minutes: 90,
          styles: ['scenario'],
          llm_provider: 'external',
        },
      }),
    );

    const { container } = render(<InterviewPlanTab />);
    await flush();
    fireEvent.click(screen.getByRole('button', { name: /生成历史/ }));
    await flush();
    const row = screen.getByText('历史归档计划').closest('li') as HTMLLIElement;

    fireEvent.click(within(row).getByRole('button', { name: /查看/ }));
    await flush();
    expect(mockedFetchJob).toHaveBeenCalledWith('job-old-plan');
    expect(screen.getByText(/已载入历史任务的结果/)).toBeTruthy();
    expect(container.querySelector('#ip-plan-result')?.textContent).toContain('历史归档计划');

    fireEvent.click(within(row).getByRole('button', { name: /复用参数/ }));
    await flush();
    const companyInput = screen.getByPlaceholderText(/某 AI 应用团队/) as HTMLInputElement;
    const roleInput = screen.getByPlaceholderText(/AI Agent 开发工程师/) as HTMLInputElement;
    const salaryInput = screen.getByPlaceholderText(/10-20K/) as HTMLInputElement;
    const jdBox = container.querySelector('textarea.ip-textarea-jd') as HTMLTextAreaElement;
    const resumeBox = container.querySelector('textarea.ip-textarea-resume') as HTMLTextAreaElement;
    expect(companyInput.value).toBe('历史公司');
    expect(roleInput.value).toBe('历史岗位');
    expect(salaryInput.value).toBe('18-25K');
    expect(jdBox.value).toContain('历史归档的岗位 JD 内容');
    expect(resumeBox.value).toContain('历史归档的简历内容');
    expect(screen.getByLabelText('自定义面试时长（分钟）')).toHaveProperty('value', '90');
    expect(screen.getByRole('radio', { name: '外部 LLM' }).getAttribute('aria-checked')).toBe('true');
    expect(screen.getByText(/已载入这条历史任务的参数/)).toBeTruthy();
  });

  it('资料档案支持三类筛选、载入表单/题库与删除，并可手动保存当前 JD', async () => {
    const jdArchive = makeArchiveItem({
      id: 'arc-jd',
      kind: 'jd',
      title: '存档 JD',
      summary: '负责企业级 Agent 落地',
    });
    const bankArchive = makeArchiveItem({
      id: 'arc-bank',
      kind: 'bank',
      kindLabel: '题库档案',
      title: '存档题库',
      questionCount: 1,
      sourceJobId: 'job-old-bank',
      content: undefined,
    });
    const resumeArchive = makeArchiveItem({
      id: 'arc-resume',
      kind: 'resume',
      kindLabel: '简历档案',
      title: '档案简历',
      company: '',
      role: 'AI Agent 开发工程师',
      salary: '',
    });
    mockedArchives.mockImplementation(async (input) => {
      const kind = input?.kind ?? 'jd';
      const item = kind === 'jd' ? jdArchive : kind === 'bank' ? bankArchive : resumeArchive;
      return { items: [item], total: 1, limit: 8, offset: 0 };
    });
    mockedSaveArchive.mockResolvedValue({ ...jdArchive, deduped: false });
    mockedArchiveDetail.mockImplementation(async (archiveId) => {
      if (archiveId === 'arc-resume') {
        return {
          ...resumeArchive,
          content: {
            resume: '这是从档案载入的候选人简历内容，包含 FastAPI 与 Redis 后台队列项目经验。',
            fileName: '档案简历.md',
          },
        };
      }
      if (archiveId === 'arc-bank') {
        return { ...bankArchive, content: { plan: samplePlan } };
      }
      return { ...jdArchive, content: { jd: '存档的 JD 正文', extra: '偏工程落地', jdMeta: null } };
    });
    mockedDeleteArchive.mockResolvedValue({ ok: true, deletedId: 'arc-bank' });

    const { container } = render(<InterviewPlanTab />);
    await flush();

    // 默认展示 JD 档案；资料档案默认收起，展开后才渲染筛选与列表
    expect(mockedArchives).toHaveBeenCalledWith(expect.objectContaining({ kind: 'jd', offset: 0, limit: 8 }));
    expect(screen.queryByText('存档 JD')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /资料档案/ }));
    await flush();
    expect(screen.getByText('存档 JD')).toBeTruthy();

    // 切换简历档案并载入回候选人简历输入框
    fireEvent.click(screen.getByRole('button', { name: '简历档案' }));
    await flush();
    expect(mockedArchives).toHaveBeenLastCalledWith(expect.objectContaining({ kind: 'resume', offset: 0 }));
    const resumeRow = screen.getByText('档案简历').closest('li') as HTMLLIElement;
    fireEvent.click(within(resumeRow).getByRole('button', { name: /载入简历/ }));
    await flush();
    expect(mockedArchiveDetail).toHaveBeenCalledWith('arc-resume');
    expect((container.querySelector('textarea.ip-textarea-resume') as HTMLTextAreaElement).value)
      .toContain('这是从档案载入的候选人简历内容');
    expect(screen.getByText(/已从简历档案/)).toBeTruthy();

    // 切换题库档案并查看：结果面板渲染归档的模拟面试计划
    fireEvent.click(screen.getByRole('button', { name: '题库档案' }));
    await flush();
    const bankRow = screen.getByText('存档题库').closest('li') as HTMLLIElement;
    expect(within(bankRow).getByText('生成自动归档')).toBeTruthy();
    fireEvent.click(within(bankRow).getByRole('button', { name: /查看题库/ }));
    await flush();
    expect(mockedArchiveDetail).toHaveBeenCalledWith('arc-bank');
    expect(container.querySelector('#ip-plan-result')?.textContent).toContain('队列恢复测试计划');

    // 删除题库档案需二次确认，确认后从列表移除
    fireEvent.click(within(bankRow).getByRole('button', { name: /删除/ }));
    expect(within(bankRow).getByText(/删除后不可恢复/)).toBeTruthy();
    expect(mockedDeleteArchive).not.toHaveBeenCalled();
    fireEvent.click(within(bankRow).getByRole('button', { name: '确认删除' }));
    await flush();
    expect(mockedDeleteArchive).toHaveBeenCalledWith('arc-bank');
    expect(screen.queryByText('存档题库')).toBeNull();
    expect(screen.getByText(/已删除这份/)).toBeTruthy();

    // 手动保存当前 JD 到档案
    fireEvent.click(screen.getByRole('button', { name: /存入 JD 档案/ }));
    await flush();
    expect(mockedSaveArchive).toHaveBeenCalledWith(expect.objectContaining({
      kind: 'jd',
      jd: expect.stringContaining('岗位职责'),
    }));
    expect(screen.getByText(/已存入JD 档案/)).toBeTruthy();
  });

  it('选择外部 LLM 后提交 external 通道，结果标明实际通道与模型名', async () => {
    mockedSubmitPlan.mockResolvedValue(
      makePlanJob({ id: 'job-ext-12345678', llmProvider: 'external' }),
    );
    mockedFetchJob
      .mockResolvedValueOnce(
        makePlanJob({
          id: 'job-ext-12345678',
          status: 'running',
          stage: 'generating',
          llmProvider: 'external',
        }),
      )
      .mockResolvedValueOnce(
        makePlanJob({
          id: 'job-ext-12345678',
          status: 'done',
          stage: 'done',
          llmProvider: 'external',
          result: { ...samplePlan, provider: 'external', model: 'deepseek-v4.1-flash' },
        }),
      );

    render(<InterviewPlanTab />);
    await flush();
    const externalRadio = screen.getByRole('radio', { name: '外部 LLM' });
    fireEvent.click(externalRadio);
    await flush();
    expect(externalRadio.getAttribute('aria-checked')).toBe('true');

    fireEvent.click(screen.getByRole('button', { name: /生成模拟面试计划/ }));
    await flush();
    expect(mockedSubmitPlan).toHaveBeenCalledWith(
      expect.objectContaining({
        llmProvider: 'external',
        llmModel: 'deepseek-v4.1-flash-1017',
      }),
    );
    await flush();
    expect(screen.getByText(/外部 LLM · deepseek-v4\.1-flash-1017 正在生成结构化题目/)).toBeTruthy();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    await flush();
    expect(screen.getAllByText(/外部 LLM · deepseek-v4\.1-flash/).length).toBeGreaterThan(0);
  });

  it('快捷请求按指定通道自动提交一次并回调消费，重复 nonce 不重复提交', async () => {
    mockedSubmitPlan.mockResolvedValue(
      makePlanJob({ id: 'job-quick-12345678', llmProvider: 'local' }),
    );
    mockedFetchJob.mockResolvedValue(
      makePlanJob({
        id: 'job-quick-12345678',
        status: 'running',
        stage: 'generating',
        llmProvider: 'local',
      }),
    );
    const onHandled = vi.fn();
    const { rerender } = render(
      <InterviewPlanTab
        quickRequest={{ provider: 'local', nonce: 7 }}
        onQuickRequestHandled={onHandled}
      />,
    );
    await flush();

    expect(mockedSubmitPlan).toHaveBeenCalledTimes(1);
    expect(mockedSubmitPlan).toHaveBeenCalledWith(
      expect.objectContaining({ llmProvider: 'local' }),
    );
    expect(onHandled).toHaveBeenCalledWith(7);
    expect(screen.getByRole('radio', { name: '本地 LLM' }).getAttribute('aria-checked')).toBe('true');

    rerender(
      <InterviewPlanTab
        quickRequest={{ provider: 'local', nonce: 7 }}
        onQuickRequestHandled={onHandled}
      />,
    );
    await flush();
    expect(mockedSubmitPlan).toHaveBeenCalledTimes(1);
  });

  it('历史记录展示外部/本地模型通道与模型名', async () => {
    mockedHistory.mockResolvedValue({
      items: [
        makeHistoryItem({
          id: 'job-history-ext',
          title: '外部通道计划',
          llmProvider: 'external',
          provider: 'external',
          model: 'deepseek-v4.1-flash',
        }),
        makeHistoryItem({
          id: 'job-history-local',
          title: '本地通道计划',
          llmProvider: 'local',
          provider: 'local',
          model: 'qwen4-test',
        }),
      ],
      total: 2,
      limit: 8,
      offset: 0,
    });

    render(<InterviewPlanTab />);
    await flush();
    fireEvent.click(screen.getByRole('button', { name: /生成历史/ }));
    await flush();

    expect(screen.getByText(/外部 LLM · deepseek-v4\.1-flash/)).toBeTruthy();
    expect(screen.getByText(/本地 LLM · qwen4-test/)).toBeTruthy();
  });

  it('生成的面试题支持星标收藏与只看收藏筛选，并能在重新打开后保留', async () => {
    mockedSubmitPlan.mockResolvedValue(makePlanJob({ id: 'job-star-12345678' }));
    mockedFetchJob
      .mockResolvedValueOnce(
        makePlanJob({ id: 'job-star-12345678', status: 'running', stage: 'generating' }),
      )
      .mockResolvedValueOnce(
        makePlanJob({
          id: 'job-star-12345678',
          status: 'done',
          stage: 'done',
          result: samplePlan,
        }),
      );

    const first = render(<InterviewPlanTab />);
    await flush();
    // 资料档案与生成历史默认收起，生成题结果区不会被历史列表推到很下面
    expect(screen.getByRole('button', { name: /资料档案/ }).getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByRole('button', { name: /生成历史/ }).getAttribute('aria-expanded')).toBe('false');
    expect(first.container.querySelector('.ip-question-card')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /生成模拟面试计划/ }));
    await flush();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    await flush();

    const question = '请设计一个刷新不丢任务的队列方案';
    expect(screen.getByText(question)).toBeTruthy();
    const starButton = screen.getByRole('button', { name: '收藏第 1 题' });
    fireEvent.click(starButton);
    expect(screen.getByRole('button', { name: '取消收藏第 1 题' }).getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByText('已收藏')).toBeTruthy();
    expect(screen.getByText('★ 已收藏 1')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '只看收藏题' }));
    expect(screen.getByText(question)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '查看全部题目' }));
    expect(screen.getByText(question)).toBeTruthy();

    // 模拟刷新页面：卸载后重新挂载，计划从本地保存恢复，星标仍在
    first.unmount();
    render(<InterviewPlanTab />);
    await flush();
    expect(screen.getByText(question)).toBeTruthy();
    expect(screen.getByRole('button', { name: '取消收藏第 1 题' })).toBeTruthy();
  });

  it('生成题支持单题加入题库并持久显示已在题库，刷新后仍保留', async () => {
    const planWithAnswer: InterviewPlan = {
      ...samplePlan,
      questions: [
        {
          ...samplePlan.questions[0],
          referenceAnswer: '用任务表 + 幂等键保证刷新不丢任务。',
          answerOutline: ['任务表', '幂等键'],
          assess: ['队列持久化'],
          followUps: ['如何防止重复执行？'],
        },
      ],
    };
    mockedSubmitPlan.mockResolvedValue(makePlanJob({ id: 'job-bank-12345678' }));
    mockedFetchJob
      .mockResolvedValueOnce(
        makePlanJob({ id: 'job-bank-12345678', status: 'running', stage: 'generating' }),
      )
      .mockResolvedValueOnce(
        makePlanJob({
          id: 'job-bank-12345678',
          status: 'done',
          stage: 'done',
          result: planWithAnswer,
        }),
      );
    mockedAddQuestion.mockResolvedValue({
      created: true,
      item: {
        id: 'NEW-ABC123DEF456',
        group: 'custom',
        groupLabel: '新题收藏',
        resumeGroup: 'custom',
        resumeGroupLabel: '示例公司 · AI Agent 开发工程师',
        track: 'general',
        type: 'scenario',
        difficulty: '中档',
        source: 'AI生成',
        bookId: null,
        bookPage: null,
        chapter: '新题收藏',
        title: '请设计一个刷新不丢任务的队列方案',
        question: '请设计一个刷新不丢任务的队列方案',
        answer: '用任务表 + 幂等键保证刷新不丢任务。',
        followUps: ['如何防止重复执行？'],
        rubric: ['队列持久化'],
        tags: ['示例公司', 'AI Agent 开发工程师'],
        zone: 'new',
      },
    } as never);

    const first = render(<InterviewPlanTab />);
    await flush();
    fireEvent.click(screen.getByRole('button', { name: /生成模拟面试计划/ }));
    await flush();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    await flush();

    const addButton = screen.getByRole('button', { name: '把第 1 题加入题库' });
    fireEvent.click(addButton);
    await flush();
    expect(mockedAddQuestion).toHaveBeenCalledWith(
      expect.objectContaining({
        question: '请设计一个刷新不丢任务的队列方案',
        referenceAnswer: '用任务表 + 幂等键保证刷新不丢任务。',
        answerOutline: ['任务表', '幂等键'],
        company: '示例公司',
        role: 'AI Agent 开发工程师',
      }),
    );
    const addedButton = screen.getByRole('button', { name: '第 1 题已在题库' });
    expect(addedButton.textContent).toContain('已在题库');
    expect((addedButton as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/已加入题库新题区（NEW-ABC123DEF456）/)).toBeTruthy();

    // 全部加入题库：已经加过的题不会再重复请求
    fireEvent.click(screen.getByRole('button', { name: '全部加入题库' }));
    await flush();
    expect(mockedAddQuestion).toHaveBeenCalledTimes(1);
    expect(screen.getByText('本计划的题目都已经在题库里了。')).toBeTruthy();

    // 模拟刷新页面：已加入状态从本地记录恢复
    first.unmount();
    render(<InterviewPlanTab />);
    await flush();
    expect(screen.getByRole('button', { name: '第 1 题已在题库' })).toBeTruthy();
  });
});