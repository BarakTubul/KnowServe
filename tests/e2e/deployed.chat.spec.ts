// Deployed chat smoke (M4 follow-up, Owner decision 2026-12-15). Real stack through the Pages
// proxy: one Demo visitor (a temporary user, removed by the Demo retention job) picks Finance,
// checks that chat is enabled, opens the chat page and asks one question no document answers.
// That runs the embedding call (OpenAI key and secret binding), the pgvector search, the quota
// and budget write path and the saved not-found reply, without a model call, so OpenRouter
// slowness cannot fail a deploy (provider failures are covered by the chat-failure alert).
// Cost per run: one tiny embedding call; it uses 1 of the Demo's questions and 1 of the shared
// daily limit. Run after every deploy by deploy.yml, or by hand:
//   E2E_BASE_URL=https://<pages host> pnpm --filter @knowserve/frontend exec playwright test deployed.chat.spec.ts
import { expect, test } from '@playwright/test';

// Must match NOT_FOUND_EN in apps/api/src/knowserve_api/chat/prompt.py.
const NOT_FOUND = 'I could not find this in the documents you can access.';
// Unrelated to every company document, so retrieval finds nothing above the threshold.
const QUESTION = 'Deploy smoke check: what is the boiling point of tungsten on Mars?';

test.setTimeout(120_000);

test('m4_deployed_chat_smoke_demo_gets_the_not_found_reply_without_a_model_call', async ({
  page,
}) => {
  const baseUrl = process.env['E2E_BASE_URL'];
  if (!baseUrl) throw new Error('E2E_BASE_URL is required. Not skipping.');

  await page.goto(`${baseUrl}/login`);
  await page.getByRole('button', { name: 'Try Demo' }).click();
  await page.getByRole('button', { name: /Finance/ }).click();
  await expect(page.getByTestId('active-department')).toContainText('Finance');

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
  await expect(page.getByTestId('chat-answer')).toContainText(NOT_FOUND, { timeout: 60_000 });
  await expect(page.getByTestId('chat-citation')).toHaveCount(0);
  await expect(page.getByTestId('chat-list-item').first()).toBeVisible({ timeout: 15_000 });
});
