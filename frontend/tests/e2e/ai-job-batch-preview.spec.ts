/**
 * AI 任务中心批处理预览 e2e（mock，锁住模式切换 / 预览口径 / 跳过原因 / 按钮状态）。
 *
 * 7.2 拆分后控制台不在 Media 主站路由内，本 spec 通过 tests/e2e/entries/ 下的
 * 测试专用入口挂载真实 TranscriberPage / VideoAiJobCenter，再用 page.route 拦 /api/**。
 * 不触发真实入队：预览走 dry-run，入队按钮只校验可用/禁用状态，不点击提交。
 *
 * 覆盖的任务状态 mock：已有字幕+已有总结、有字幕无总结、无字幕、AI 任务失败、
 * 正在运行、外部 LLM 已总结成功。
 */
import { test, expect, type Page, type Locator } from '@playwright/test';

const ENTRY_PATH = '/tests/e2e/entries/transcriber.html';

interface MockJob {
  id: string;
  video_id: number;
  video_title: string | null;
  duration: number | null;
  status: string;
  stage: string;
  message: string;
  error: string | null;
  whisper_engine: string | null;
  whisper_model: string;
  language: string;
  do_summary: boolean;
  word_limit: number;
  cpu_threads: number | null;
  compute_type: string | null;
  device_type: string | null;
  subtitle_correction_enabled: boolean | null;
  subtitle_correction_scope: 'full' | 'off' | null;
  subtitle_correction_prompt: string | null;
  summary_error: string | null;
  created_at: string;
  started_at: string | null;
  updated_at: string;
}

const job = (over: Partial<MockJob>): MockJob => ({
  id: `job-${over.video_id ?? 1}`,
  video_id: 1,
  video_title: 'Mock 视频',
  duration: 600,
  status: 'queued',
  stage: 'queued',
  message: 'Queued for processing',
  error: null,
  whisper_engine: 'faster-whisper',
  whisper_model: 'qwen3-4b',
  language: 'zh',
  do_summary: true,
  word_limit: 320,
  cpu_threads: 4,
  compute_type: 'int8',
  device_type: 'cpu',
  subtitle_correction_enabled: false,
  subtitle_correction_scope: 'off',
  subtitle_correction_prompt: null,
  summary_error: null,
  created_at: '2026-12-01T00:00:00Z',
  started_at: null,
  updated_at: '2026-12-01T00:10:00Z',
  ...over,
});

const MOCK_JOBS = {
  items: [
    // 已有字幕 + 已有总结（本地总结完成）
    job({ video_id: 101, video_title: '已完成视频一（本地总结）', status: 'completed', stage: 'completed', message: 'Processing complete', started_at: '2026-11-30T20:00:00Z' }),
    // 有字幕无总结
    job({ video_id: 202, video_title: '有字幕无总结视频', status: 'queued', stage: 'queued' }),
    // 无字幕
    job({ video_id: 203, video_title: '无字幕视频', status: 'queued', stage: 'queued' }),
    // 正在运行
    job({ video_id: 204, video_title: '正在运行视频', status: 'running', stage: 'transcribing', message: 'Transcribing audio', started_at: '2026-12-01T00:05:00Z' }),
    // AI 任务失败（总结阶段失败）
    job({ video_id: 205, video_title: '失败任务视频', status: 'failed', stage: 'summarizing', message: '总结生成失败', error: '外部 LLM 返回错误', summary_error: '外部 LLM 总结失败' }),
    // 外部 LLM 已总结成功
    job({ video_id: 206, video_title: '外部总结成功视频', status: 'completed', stage: 'completed', message: 'Processing complete', started_at: '2026-11-30T21:00:00Z' }),
  ],
  total: 6,
  running: 1,
  queued: 2,
  failed: 1,
  completed: 2,
};

interface SkippedItem {
  video_id: number;
  title: string;
  reason: string;
}

function batchResponse(mode: string) {
  const base = {
    requested: 6,
    enqueued: 0,
    active: 1,
    already_done: 1,
    failed: 1,
    limited: false,
    max_enqueue: 999999,
  };
  const skipped: Record<string, SkippedItem[]> = {
    unfinished: [
      { video_id: 101, title: '已完成视频一（本地总结）', reason: 'complete' },
      { video_id: 204, title: '正在运行视频', reason: 'active_job' },
    ],
    all: [{ video_id: 204, title: '正在运行视频', reason: 'active_job' }],
    failed_only: [
      { video_id: 101, title: '已完成视频一（本地总结）', reason: 'complete' },
      { video_id: 202, title: '有字幕无总结视频', reason: 'not_failed' },
      { video_id: 203, title: '无字幕视频', reason: 'not_failed' },
    ],
  };
  const eligible: Record<string, string[]> = {
    unfinished: ['202', '203'],
    all: ['101', '202', '203'],
    failed_only: ['205'],
  };
  const picked = skipped[mode] ?? [];
  const pickedIds = eligible[mode] ?? [];
  return {
    ...base,
    mode,
    eligible: pickedIds.length,
    skipped: picked.length,
    job_ids: pickedIds,
    skipped_items: picked,
  };
}

async function mockConsoleApi(page: Page) {
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;

    if (path === '/api/auth/me') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ id: 1, username: 'mock', display_name: 'Mock', role: 'admin' }) });
    }
    if (path === '/api/categories/tree/videos') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([{ id: 4015, name: 'Mock 课程', full_path: '/videos/mock', children: [], video_count: 6, video_ids: [101, 202, 203, 204, 205, 206] }]),
      });
    }
    if (path === '/api/ai-jobs') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MOCK_JOBS) });
    }
    if (path === '/api/admin/ai-jobs/queue') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ paused: false, running: 1, queued: 2, failed: 1, completed: 2 }) });
    }
    if (path === '/api/admin/transcription-settings') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({}) });
    }
    if (path === '/api/ai-jobs/batch') {
      const body = (route.request().postDataJSON() ?? {}) as { mode?: string };
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(batchResponse(body.mode ?? 'unfinished')) });
    }
    if (path === '/api/videos') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [], total: 0, page: 1, page_size: 20 }) });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({}) });
  });
}

function jobCenter(page: Page): Locator {
  return page.locator('.theme-surface:has(h3:has-text("AI 任务中心"))');
}

test.describe('AI 任务中心批处理预览（mock）', () => {
  test.beforeEach(async ({ page }) => {
    await mockConsoleApi(page);
    await page.goto(ENTRY_PATH);
    // 勾选左侧 mock 课程，形成待处理视频范围（移动端默认停在目录 tab）。
    await page.getByRole('checkbox', { name: /Mock 课程/ }).check();
    // 移动端（≤767px）控制台用「目录/设置/任务」标签页切换，任务中心藏在「任务」tab 下。
    const width = page.viewportSize()?.width ?? 1024;
    if (width < 768) {
      await page.getByRole('tab', { name: /任务/ }).click();
    }
    await expect(jobCenter(page).getByRole('heading', { name: 'AI 任务中心' })).toBeVisible();
  });

  test('继续未完成：预览不含已完成视频，已完成项进入跳过列表', async ({ page }) => {
    const center = jobCenter(page);
    await center.getByRole('button', { name: '预览' }).click();
    await expect(center.locator('text=可处理 2')).toBeVisible();

    const skippedLines = center.getByTestId('batch-skipped-item');
    // 已完成视频被跳过，跳过原因展示可读标签。
    await expect(skippedLines.filter({ hasText: '已完成视频一（本地总结）' })).toHaveCount(1);
    // 未完成候选（202/203）不在跳过条目里。
    await expect(skippedLines.filter({ hasText: '有字幕无总结视频' })).toHaveCount(0);
    await expect(skippedLines.filter({ hasText: '无字幕视频' })).toHaveCount(0);
  });

  test('全部重跑：预览允许包含已完成视频，已完成项不再出现在跳过列表', async ({ page }) => {
    const center = jobCenter(page);
    await center.getByRole('button', { name: '全部重跑' }).click();
    await center.getByRole('button', { name: '预览' }).click();
    await expect(center.locator('text=可处理 3')).toBeVisible();
    // 已完成视频允许入队，因此跳过条目里不再出现它。
    const skippedLines = center.getByTestId('batch-skipped-item');
    await expect(skippedLines.filter({ hasText: '已完成视频一（本地总结）' })).toHaveCount(0);
  });

  test('只重试失败：跳过原因汇总可读，非失败视频逐条列出跳过理由', async ({ page }) => {
    const center = jobCenter(page);
    await center.getByRole('button', { name: '只重试失败' }).click();
    await center.getByRole('button', { name: '预览' }).click();
    await expect(center.locator('text=可处理 1')).toBeVisible();

    // 跳过原因汇总：中文标签 + 计数。
    await expect(center.locator('text=跳过原因：')).toBeVisible();
    const summary = center.locator('p.truncate', { hasText: '跳过原因' });
    await expect(summary).toContainText('已完成');
    await expect(summary).toContainText('最近不是失败');

    // 非失败候选逐条可读（限定跳过条目块）。
    const skippedLines = center.getByTestId('batch-skipped-item');
    await expect(skippedLines.filter({ hasText: '有字幕无总结视频' })).toHaveCount(1);
    await expect(skippedLines.filter({ hasText: '无字幕视频' })).toHaveCount(1);
  });

  test('预览成功后入队/预览按钮可用；批处理区域无横向溢出', async ({ page }) => {
    const center = jobCenter(page);
    await center.getByRole('button', { name: '预览' }).click();
    await expect(center.locator('text=可处理 2')).toBeVisible();

    const previewBtn = center.getByRole('button', { name: '预览' });
    const enqueueBtn = center.getByRole('button', { name: '入队' });
    await expect(previewBtn).toBeEnabled();
    await expect(enqueueBtn).toBeEnabled();

    const overflow = await center.evaluate((el) => ({
      scrollWidth: el.scrollWidth,
      clientWidth: el.clientWidth,
    }));
    expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.clientWidth + 2);
  });
});
