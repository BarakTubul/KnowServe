// Deployed smoke on ONE shared Demo session: department isolation and authorization first (see
// support/permission-checks.ts; no model call), then chat. Production allows 5 Demo starts per hour
// per IP, so these tests must not start a second Demo. Serial: a failure never restarts the worker
// into another start, and a permission failure stops the run before the model call.
//
// Deployed chat smoke (M4 follow-up, Owner decision 2026-12-15). Real stack through the Pages
// proxy: one Demo visitor (a temporary user, removed by the Demo retention job) picks Finance,
// checks that chat is enabled, opens the chat page and asks one company question no document
// answers. That runs the embedding call (OpenAI key and secret binding), the pgvector search, the
// quota and budget write path and the saved not-found reply. Both chat modes must pass: the
// pipeline replies without a model call; the conversational modes call the model (OpenRouter), so
// a provider outage fails this smoke there (M6-AC22).
// Cost per run: one or two tiny embedding calls and, in the conversational modes, one small model
// answer; it uses some of the Demo's allowance and of the shared daily limit. Run after every
// deploy by deploy.yml, or by hand:
//   E2E_BASE_URL=https://<pages host> pnpm --filter @knowserve/frontend exec playwright test deployed.chat.spec.ts
import { expect, test, type Page } from '@playwright/test';
import { checkDepartmentIsolation, checkRefusedRequests } from './support/permission-checks';

// Must match NOT_FOUND_EN in apps/api/src/knowserve_api/chat/prompt.py.
const NOT_FOUND = 'I could not find this in the documents you can access.';
// A company matter that no document covers. It must not be off-topic: the conversational chat
// answers an unrelated request with a redirect in its own words, not the fixed sentence.
const QUESTION = 'What is the company policy on bringing a pet iguana to the office?';

test.describe.configure({ mode: 'serial' });
test.setTimeout(120_000);

let baseUrl: string;
let page: Page;

test.beforeAll(async ({ browser }) => {
  test.setTimeout(120_000); // hooks do not take the file's timeout; a cold start can be slow
  const url = process.env['E2E_BASE_URL'];
  if (!url) throw new Error('E2E_BASE_URL is required. Not skipping.');
  baseUrl = url;

  page = await browser.newPage();
  await page.goto(`${baseUrl}/login`);
  await page.getByRole('button', { name: 'Try Demo' }).click();
  await page.getByRole('button', { name: /Finance/ }).click();
  await expect(page.getByTestId('active-department')).toContainText('Finance');
});

test.afterAll(async () => {
  await page?.close();
});

test('sec02_deployed_department_cannot_list_or_open_another_departments_documents', async () => {
  await checkDepartmentIsolation(page, baseUrl);
});

test('sec06_auth14_deployed_anonymous_non_admin_and_csrf_less_requests_are_refused', async ({
  playwright,
}) => {
  const anonymous = await playwright.request.newContext();
  try {
    await checkRefusedRequests(page, baseUrl, anonymous);
  } finally {
    await anonymous.dispose();
  }
});

test('m4_deployed_chat_smoke_demo_gets_the_not_found_reply', async () => {
  // Chat status: enabled for everyone, with questions left for this Demo visitor.
  const status = await page.request.get(`${baseUrl}/api/v1/chat/status`);
  expect(status.status()).toBe(200);
  const body = (await status.json()) as {
    available: boolean;
    reason: string;
    remaining_today: number;
  };
  expect(body.reason).toBe('ok');
  expect(body.available).toBe(true);
  expect(body.remaining_today).toBeGreaterThan(0);

  // The chat page and the (empty) conversation list load.
  await page.goto(`${baseUrl}/chat`);
  await expect(page.getByTestId('chat-list')).toBeVisible({ timeout: 30_000 });

  // One question no document answers: the fixed not-found reply, saved as a conversation.
  const box = page.getByRole('textbox', { name: 'Your question' });
  await box.fill(QUESTION);
  await box.press('Enter');
  await expect(page.getByTestId('chat-answer')).toContainText(NOT_FOUND, {
    timeout: 60_000,
  });
  await expect(page.getByTestId('chat-citation')).toHaveCount(0);
  await expect(page.getByTestId('chat-list-item').first()).toBeVisible({
    timeout: 15_000,
  });
});
