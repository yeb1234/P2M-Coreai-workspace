import { defineConfig, devices } from '@playwright/test';

// 外部联调时通过 P2M_E2E_BASE_URL 指向已经在跑的 dev server（例如 12323）。
// 未设置时保持旧默认（12322），并由 webServer 自行拉起；设置了外部 baseURL 后
// 不再 spawn 第二个 dev server，避免误占 12322（该端口属于另一个项目）。
const externalBaseUrl = process.env.P2M_E2E_BASE_URL;

export default defineConfig({
  testDir: './tests/e2e',
  timeout: 30_000,
  expect: {
    timeout: 5_000,
  },
  fullyParallel: true,
  reporter: [['list']],
  use: {
    baseURL: externalBaseUrl || 'http://127.0.0.1:12322',
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
  },
  webServer: externalBaseUrl
    ? undefined
    : {
        command: 'npm run dev -- --host 127.0.0.1 --port 12322',
        url: 'http://127.0.0.1:12322',
        reuseExistingServer: true,
        timeout: 60_000,
      },
  projects: [
    {
      name: 'chromium-desktop',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } },
    },
    {
      name: 'chromium-narrow',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1024, height: 768 } },
    },
    {
      name: 'chromium-mobile',
      use: { ...devices['Pixel 7'], browserName: 'chromium' },
    },
  ],
});
