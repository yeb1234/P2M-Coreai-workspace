/**
 * 真实后端 smoke（默认跳过，仅在显式开启时执行）。
 *
 * 启用方式（PowerShell）：
 *   $env:P2M_E2E_REAL_BACKEND='1'
 *   $env:P2M_E2E_USER='<用户名>'
 *   $env:P2M_E2E_PASSWORD='<密码>'
 *   $env:P2M_E2E_BASE_URL='http://127.0.0.1:12323'
 *   npx playwright test tests/e2e/real-backend-smoke.spec.ts
 *
 * 约束：
 * - 账号密码只从环境变量读取，测试源码不写死真实账号。
 * - 只读链路：登录、当前用户、视频列表、助手运行时设置、健康检查、
 *   AI 任务队列状态、媒体素材状态；不触发转写、不入队真实任务、不改数据。
 * - 后端未启动 / /ready 不通时，在进入 UI 断言前就抛出明确错误，
 *   避免报一堆 selector 超时。
 */
import { test, expect, type Page, type APIResponse } from '@playwright/test';

const REAL_BACKEND =
  process.env.P2M_E2E_REAL_BACKEND === '1' || process.env.P2M_E2E_REAL_BACKEND === 'true';
const BASE_URL = process.env.P2M_E2E_BASE_URL || 'http://127.0.0.1:12322';
const E2E_USER = process.env.P2M_E2E_USER ?? '';
const E2E_PASSWORD = process.env.P2M_E2E_PASSWORD ?? '';

test.skip(
  !REAL_BACKEND,
  '真实后端 smoke 仅在 P2M_E2E_REAL_BACKEND=1 时执行；默认跳过，不依赖本机后端。',
);

test.describe('真实后端 smoke（只读）', () => {
  test.beforeAll(async ({ request }) => {
    // 公开探活端点；不通就直接给明确失败原因，不进入后续 UI/selector 断言。
    let ready: APIResponse | null = null;
    try {
      ready = await request.get(`${BASE_URL}/ready`, { timeout: 5_000 });
    } catch {
      ready = null;
    }
    if (!ready || !ready.ok()) {
      throw new Error(
        `后端未启动或 /ready 不通（${BASE_URL}/ready，HTTP ${ready?.status() ?? '不可达'}）。` +
          '请先启动后端（12302）并确认前端 dev server 代理正常，再跑本 spec。',
      );
    }
    if (!E2E_USER || !E2E_PASSWORD) {
      throw new Error('缺少环境变量 P2M_E2E_USER / P2M_E2E_PASSWORD，无法执行真实登录 smoke。');
    }
  });

  async function authedGetJson(page: Page, path: string) {
    const res = await page.request.get(`${BASE_URL}${path}`);
    expect(
      res.ok(),
      `${path} 应返回 2xx，实际 ${res.status()}（后端未启动、接口不可用或会话已失效）`,
    ).toBeTruthy();
    return res.json();
  }

  test('登录后贯通：当前用户 → 工作台 → 视频站 → 助手设置 → 健康/队列/媒体素材只读接口', async ({
    page,
  }) => {
    // 1. 打开应用，进入登录表单（全新上下文无会话）。
    await page.goto(BASE_URL, { waitUntil: 'networkidle' });

    const usernameInput = page.locator('#auth-username');
    if (await usernameInput.count()) {
      await expect(usernameInput).toBeVisible();
      await page.locator('#auth-username').fill(E2E_USER);
      await page.locator('#auth-password').fill(E2E_PASSWORD);
      await page.getByRole('button', { name: '登录' }).click();
      // 登录成功后前端会整页重载，等待主站外壳出现。
      await page.waitForLoadState('networkidle');
      await page.waitForSelector('aside, main.app-main, main', { timeout: 10_000 });
    }

    // 2. 当前用户状态（鉴权后读取 /api/auth/me）。
    const me = await authedGetJson(page, '/api/auth/me');
    expect(me.username || me.display_name, '当前用户应返回用户名/展示名').toBeTruthy();
    expect(['member', 'admin', 'manager']).toContain(me.role);

    // 3. 工作台：主站外壳渲染，标题为工作台。
    await page.goto(`${BASE_URL}/#/`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle');
    await expect(page.locator('main.app-main, main').first()).toBeVisible();
    await expect(page).toHaveTitle(/工作台/);

    // 4. IT 视频站：视频列表由真实后端返回，页面渲染出视频/目录条目。
    await page.goto(`${BASE_URL}/#/video`, { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('.video-card-grid', { timeout: 10_000 });
    await page.waitForLoadState('networkidle');
    const gridChildren = page.locator('.video-card-grid > *');
    await expect(gridChildren.first()).toBeVisible();
    const childTexts = await gridChildren.allInnerTexts();
    expect(childTexts.some((t) => t.trim().length > 0), '视频列表应至少渲染一条真实条目').toBeTruthy();

    const videos = await authedGetJson(page, '/api/videos?limit=3');
    expect(Array.isArray(videos.items), '/api/videos 应返回 items 数组').toBeTruthy();
    expect(videos.items!.length).toBeGreaterThan(0);

    // 5. AI 助手运行时设置（只读，不保存）。
    const assistantSettings = await authedGetJson(page, '/api/admin/assistant-settings');
    expect(assistantSettings).toHaveProperty('local_model');
    expect(assistantSettings).toHaveProperty('external_model');
    expect(assistantSettings).toHaveProperty('llm_usage_policy');

    // 6. 后端健康检查：返回 checks 数组（各子项 ok 与否由后端判定，这里只校验链路通）。
    const health = await authedGetJson(page, '/api/admin/health');
    expect(Array.isArray(health.checks), '/api/admin/health 应返回 checks 数组').toBeTruthy();

    // 7. AI 任务队列状态（只读）。
    const queue = await authedGetJson(page, '/api/admin/ai-jobs/queue');
    expect(queue).toHaveProperty('paused');
    expect(queue).toHaveProperty('running');
    expect(queue).toHaveProperty('queued');

    // 8. 媒体素材状态（本轮后端新增接口，只读）。
    const mediaAssets = await authedGetJson(page, '/api/admin/media-assets/status');
    expect(mediaAssets).toHaveProperty('thumbnails');
    expect(mediaAssets).toHaveProperty('sprites');
    expect(mediaAssets.thumbnails).toHaveProperty('missing');
    expect(mediaAssets.sprites).toHaveProperty('missing');
  });
});
