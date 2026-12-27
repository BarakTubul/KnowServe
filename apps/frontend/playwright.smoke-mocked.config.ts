import { defineConfig } from '@playwright/test';

/**
 * The mocked status-page smoke (tests/e2e/smoke.mocked.spec.ts) with its own dev server.
 *   pnpm --filter @knowserve/frontend e2e:smoke-mocked
 * playwright.config.ts stays server-less: the deploy workflow uses it against the deployed URL.
 * This is NOT backend evidence. No emulator is needed.
 */
const port = Number(process.env['E2E_SMOKE_MOCKED_PORT'] ?? 5195);

export default defineConfig({
  testDir: '../../tests/e2e',
  testMatch: 'smoke.mocked.spec.ts',
  outputDir: 'test-results/smoke-mocked',
  forbidOnly: !!process.env['CI'],
  // The first test pays the dev server's on-demand compile (seen over 30 s in total on a cold start).
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: process.env['E2E_BASE_URL'] ?? `http://localhost:${port}`,
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { browserName: 'chromium' } }],
  webServer: process.env['E2E_BASE_URL']
    ? undefined
    : {
        command: `node node_modules/vite/bin/vite.js --port ${port} --strictPort`,
        url: `http://localhost:${port}`,
        reuseExistingServer: !process.env['CI'],
        timeout: 60_000,
        env: {
          VITE_FIREBASE_API_KEY: 'fake-api-key',
          VITE_FIREBASE_AUTH_DOMAIN: 'localhost',
          VITE_FIREBASE_PROJECT_ID: 'demo-knowserve',
        },
      },
});
