/**
 * 右侧播放列表拖拽宽度 e2e（mock，锁住宽度钳制、横向溢出与播放器比例）。
 *
 * 场景：
 * - 默认宽度下播放器与播放列表对齐；
 * - 拖窄 → 拖宽；
 * - 触到最小宽度不再继续缩，触到最大宽度不撑破页面；
 * - 页面级无横向滚动；播放器宽高比不被压坏；拖拽后布局稳定。
 *
 * 说明：拖拽柄复用现有 `title="拖动调整文件夹视频宽度"` 选择器，未改布局与样式。
 */
import { test, expect, type Page, type Locator } from '@playwright/test';

interface MockVideo {
  id: number;
  title: string;
  filename: string;
  filepath: string;
  file_size: number;
  duration: number;
  thumbnail: string | null;
  tags: string[] | null;
  category_id: number;
  category_path: string;
  transcription: string | null;
  transcript_segments: unknown[];
  summary: string | null;
  has_subtitles: boolean;
  has_summary: boolean;
  markdown_path: string | null;
  subtitle_path: string | null;
}

const makeVideo = (over: Partial<MockVideo>): MockVideo => ({
  id: 101,
  title: 'Mock 视频一',
  filename: 'mock-1.mp4',
  filepath: 'D:/mock/mock-1.mp4',
  file_size: 2_048_000,
  duration: 612.4,
  thumbnail: null,
  tags: null,
  category_id: 4015,
  category_path: '/videos/mock',
  transcription: null,
  transcript_segments: [],
  summary: null,
  has_subtitles: true,
  has_summary: true,
  markdown_path: null,
  subtitle_path: null,
  ...over,
});

const MOCK_VIDEOS: MockVideo[] = [
  makeVideo({ id: 101, title: '00-01-Python 语言概述', has_subtitles: true, has_summary: true }),
  makeVideo({ id: 102, title: '00-02-开发环境搭建', has_subtitles: true, has_summary: false }),
  makeVideo({ id: 103, title: '00-03-第一个程序', has_subtitles: false, has_summary: false }),
];

async function seedSession(page: Page) {
  await page.addInitScript(() => {
    window.localStorage.setItem('p2m-auth-user-id', '1');
    window.localStorage.setItem('p2m-role', 'admin');
    window.localStorage.setItem('p2m-current-user', 'Mock');
  });
}

async function mockApi(page: Page) {
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    const method = route.request().method();

    if (path === '/api/auth/me') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ id: 1, username: 'mock', display_name: 'Mock', role: 'admin' }),
      });
    }
    if (path === '/api/videos' && method === 'GET') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ items: MOCK_VIDEOS, total: MOCK_VIDEOS.length, page: 1, page_size: 20 }),
      });
    }
    const detailMatch = path.match(/^\/api\/videos\/(\d+)$/);
    if (detailMatch && method === 'GET') {
      const detail = MOCK_VIDEOS.find((v) => v.id === Number(detailMatch[1])) ?? MOCK_VIDEOS[0];
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(detail),
      });
    }
    if (/^\/api\/videos\/\d+\/file$/.test(path)) {
      return route.fulfill({ status: 204, body: '' });
    }
    if (path === '/api/admin/generate-thumbnails' && method === 'POST') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ generated: 0, total: MOCK_VIDEOS.length }),
      });
    }
    if (path === '/api/categories/tree' || path === '/api/categories/tree/videos') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
    }
    if (path === '/api/videos/history/recent' || path === '/api/videos/recent') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
    }
    if (/^\/api\/videos\/\d+\/playlist$/.test(path)) {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          videos: MOCK_VIDEOS.map((v) => ({ ...v, completed: v.id === 101, progress_percent: v.id === 101 ? 100 : 0 })),
          current_index: 0,
        }),
      });
    }
    if (path === '/api/videos/continue/last') {
      return route.fulfill({ status: 404, contentType: 'application/json', body: JSON.stringify({ detail: 'not found' }) });
    }
    // 其余用户数据 / 配置键：给空 200，避免未实现的 key 抛控制台错误。
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({}) });
  });
}

async function openPlayer(page: Page) {
  await page.goto('/#/video');
  await page.waitForSelector('.video-card-grid > *');
  await page.locator('.video-card-grid > *').first().click();
  await page.waitForSelector('.aspect-video:has(video)');
}

function playlistPanel(page: Page): Locator {
  return page.locator('[data-testid="playlist-panel"]');
}

async function dragHandle(page: Page, dx: number) {
  const handle = page.locator('[title="拖动调整文件夹视频宽度"]');
  const box = await handle.boundingBox();
  if (!box) throw new Error('拖拽柄 boundingBox 取不到');
  const cx = box.x + box.width / 2;
  const cy = box.y + box.height / 2;
  await page.mouse.move(cx, cy);
  await page.mouse.down();
  await page.mouse.move(cx + dx, cy, { steps: 10 });
  await page.mouse.up();
  await page.waitForTimeout(180);
}

async function noHorizontalOverflow(page: Page) {
  const scroll = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(scroll.scrollWidth, '页面不应出现横向滚动').toBeLessThanOrEqual(scroll.innerWidth + 2);
}

test.describe('播放列表拖拽宽度（mock）', () => {
  test.beforeEach(async ({ page }) => {
    await seedSession(page);
    await mockApi(page);
  });

  test('默认宽度：播放器与播放列表对齐，无横向溢出，播放器比例正常', async ({ page }) => {
    await openPlayer(page);
    const player = await page.locator('.aspect-video:has(video)').boundingBox();
    const panel = await playlistPanel(page).boundingBox();
    expect(player, '播放器容器应可见').toBeTruthy();
    expect(panel, '播放列表栏应可见').toBeTruthy();
    const width = page.viewportSize()?.width ?? 1024;
    if (width >= 768) {
      // 桌面/窄视口为左右并排，顶部对齐（容差 12px，避免主题间距抖动误报）。
      expect(Math.abs(player!.y - panel!.y)).toBeLessThan(12);
    }
    // 16:9 容器被挤压后比例仍落在合理区间。
    const ratio = player!.width / player!.height;
    expect(ratio).toBeGreaterThan(1.5);
    expect(ratio).toBeLessThan(2.0);
    await noHorizontalOverflow(page);
  });

  test('拖窄 → 拖宽 → 最小/最大宽度钳制，页面不撑破、布局稳定', async ({ page }) => {
    await openPlayer(page);
    const handle = page.locator('[title="拖动调整文件夹视频宽度"]');
    if (!(await handle.isVisible())) {
      test.skip('当前视口下拖拽柄随移动端布局隐藏，跳过拖拽断言。');
    }

    const start = await playlistPanel(page).boundingBox();

    // 右拖 = 面板变窄。
    await dragHandle(page, 160);
    const narrow = await playlistPanel(page).boundingBox();
    expect(narrow!.width).toBeLessThan(start!.width);
    expect(narrow!.width).toBeGreaterThanOrEqual(240);

    // 左拖 = 面板变宽。
    await dragHandle(page, -240);
    const wide = await playlistPanel(page).boundingBox();
    expect(wide!.width).toBeGreaterThan(narrow!.width);
    expect(wide!.width).toBeLessThanOrEqual(520);

    // 继续往最右拖：触到最小宽度后不再继续缩。
    await dragHandle(page, 400);
    const minBox = await playlistPanel(page).boundingBox();
    expect(minBox!.width).toBeGreaterThanOrEqual(240);

    // 继续往最左拖：触到最大宽度后不撑破页面。
    await dragHandle(page, -600);
    const maxBox = await playlistPanel(page).boundingBox();
    expect(maxBox!.width).toBeLessThanOrEqual(520);
    await noHorizontalOverflow(page);

    // 拖拽后截图稳定：连续两帧面板位置/尺寸不再漂移。
    const settle1 = await playlistPanel(page).boundingBox();
    await page.waitForTimeout(200);
    const settle2 = await playlistPanel(page).boundingBox();
    expect(settle1!.width).toBeCloseTo(settle2!.width, 0);
    expect(settle1!.x).toBeCloseTo(settle2!.x, 0);
  });

  test('窄视口（1024）下播放列表条目可读、页面无横向溢出', async ({ page }) => {
    await openPlayer(page);
    const items = playlistPanel(page).locator('p.truncate');
    await expect(items.first()).toBeVisible();
    await noHorizontalOverflow(page);
  });
});
