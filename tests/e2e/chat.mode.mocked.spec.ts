// M6 chat mode flow in a real browser against a MOCKED API (M6-AC12, M6-AC13; M6 plan section 10): an
// Admin switches the chat mode to `conversational_admins` with the confirmation, then asks in chat and
// a follow-up; the answers render with and without sources. The API is the fake in
// support/chat-fake-api.ts, which follows docs/contracts/chat-api.md. It is NOT backend evidence: the
// conversational design itself is tested in the API suites, and this checks only the screens.
import { expect, test, type Page } from "@playwright/test";
import {
  CONV_ID,
  CSRF,
  DOC_ID,
  installChatApi,
  sse,
} from "./support/chat-fake-api";

const MSG_1 = "00000000-0000-4000-8000-0000000000e1";
const MSG_2 = "00000000-0000-4000-8000-0000000000e2";

const box = (page: Page) => page.getByRole("textbox", { name: "Your question" });

/** Wait until the page has sent this message as a new stream request. */
async function sentMessage(page: Page, message: string) {
  await expect
    .poll(() =>
      page.evaluate(() => {
        const body = window.__chatStreamRequest?.body;
        return body ? (JSON.parse(body) as { message?: string }).message : null;
      }),
    )
    .toBe(message);
}

test("m6_ac13_the_admin_switches_to_conversational_admins_and_a_follow_up_is_answered", async ({
  page,
}) => {
  const api = await installChatApi(page, {
    kind: "admin",
    aiState: "admin_only",
    aiMode: "pipeline",
    allowancePercent: 80,
  });

  // The mode control shows the pipeline; the change asks first and names the next message.
  await page.goto("/admin/documents");
  const mode = page.getByTestId("ai-chat-mode");
  await expect(mode.getByTestId("ai-chat-mode-current")).toHaveText(
    "Search every question",
  );
  await expect(mode.getByTestId("ai-chat-mode-updated")).toHaveText(
    "Not changed yet",
  );
  await mode.getByTestId("ai-chat-mode-set-conversational_admins").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Change the chat mode?");
  await expect(dialog).toContainText("applies from the next message");
  await dialog.getByRole("button", { name: "Yes, change the mode" }).click();
  await expect(mode.getByTestId("ai-chat-mode-current")).toHaveText(
    "Conversational, Admins only",
  );
  await expect(mode.getByTestId("ai-chat-mode-saved")).toBeVisible();
  await expect(mode.getByTestId("ai-chat-mode-updated")).toContainText("2026");
  // Only the mode is sent; the state stays as it was.
  expect(api.putBodies).toEqual([{ mode: "conversational_admins" }]);
  await expect(page.getByTestId("ai-chat-current")).toHaveText("Admin only");

  // In chat the Admin is now answered by the conversational design: the allowance replaces the count.
  await page.goto("/chat");
  const allowance = page.getByTestId("chat-allowance");
  await expect(allowance).toContainText("80% of today's chat allowance left");
  await expect(
    allowance.getByRole("meter", { name: "Today's chat allowance" }),
  ).toBeVisible();
  await expect(page.getByTestId("chat-remaining")).toHaveCount(0);

  // A question that searches: one source.
  await box(page).fill("How many leave days do I get?");
  await box(page).press("Enter");
  await sentMessage(page, "How many leave days do I get?");
  expect(
    await page.evaluate(() => window.__chatStreamRequest?.csrf),
  ).toBe(CSRF);
  await expect(page.getByTestId("chat-phase")).toContainText("Searching");
  await api.push(
    page,
    sse("searching", { conversation_id: CONV_ID, message_id: MSG_1 }) +
      sse("generating", { sources: 1 }) +
      sse("delta", { text: "You get 20 days [S1]." }) +
      sse("done", {
        message_id: MSG_1,
        text: "You get 20 days [S1].",
        citations: [
          { label: "S1", document_id: DOC_ID, page: 3, title: "Leave policy" },
        ],
        usage_available: true,
      }),
  );
  await api.end(page);
  await expect(page.getByTestId("chat-citation")).toHaveAttribute(
    "href",
    `/documents/${DOC_ID}?page=3`,
  );
  await expect(page).toHaveURL(new RegExp(`/chat/${CONV_ID}$`));
  await expect(box(page)).toBeEnabled();

  // A follow-up the model answers from its earlier answer: `generating` with 0 sources.
  api.allowancePercent = 72;
  await box(page).fill("Say it in one line");
  await box(page).press("Enter");
  await sentMessage(page, "Say it in one line");
  expect(
    JSON.parse(
      (await page.evaluate(() => window.__chatStreamRequest?.body)) ?? "{}",
    ),
  ).toEqual({ conversation_id: CONV_ID, message: "Say it in one line" });
  await api.push(
    page,
    sse("searching", { conversation_id: CONV_ID, message_id: MSG_2 }) +
      sse("generating", { sources: 0 }),
  );
  await expect(page.getByTestId("chat-phase")).toContainText("Writing");
  await api.push(
    page,
    sse("delta", { text: "20 days of leave a year." }) +
      sse("done", {
        message_id: MSG_2,
        text: "20 days of leave a year.",
        citations: [],
        usage_available: true,
      }),
  );
  await api.end(page);

  const answers = page.getByTestId("chat-message-assistant");
  await expect(answers).toHaveCount(2);
  await expect(answers.nth(1)).toHaveAttribute("data-status", "done");
  await expect(answers.nth(1)).toContainText("20 days of leave a year.");
  // No sources panel and no "0 sources" for the answer without a search.
  await expect(answers.nth(1).getByTestId("chat-citations")).toHaveCount(0);
  await expect(answers.nth(0).getByTestId("chat-citations")).toHaveCount(1);
  await expect(page.getByText(/\b0 sources?\b/i)).toHaveCount(0);
  await expect(page.getByTestId("chat-message-failed")).toHaveCount(0);
  // The status is read again after each answer.
  await expect(allowance).toContainText("72% of today's chat allowance left");
  await expect(box(page)).toBeEnabled();
});
