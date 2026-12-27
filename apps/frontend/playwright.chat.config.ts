import { defineConfig } from '@playwright/test';

/**
 * M4 chat flows in a real browser against a MOCKED API (tests/e2e/chat.mocked.spec.ts).
 *   pnpm --filter @knowserve/frontend e2e:chat
 * The API is a page.route fake with the documented shapes (tests/e2e/support/chat-fake-api.ts) and the
 * stream is a controlled ReadableStream behind a fetch wrapper. This is NOT backend evidence and does not
 * exercise Firebase sign-in (real authentication is covered by the M1 auth flows and the backend tests).
 * No emulator is needed.
 */
const port = Number(process.env['E2E_CHAT_PORT'] ?? 5196);

export default defineConfig({
  testDir: '../../tests/e2e',
  testMatch: 'chat.*.spec.ts',
  // Own folder: each run empties its outputDir, so a shared one would drop earlier failure traces.
  outputDir: 'test-results/chat',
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
