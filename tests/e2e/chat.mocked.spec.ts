// M4 chat flows in a real browser against a MOCKED API (M4-AC19, M4-AC27): ask, stream, cite, stop, error,
// the unavailable state, history with a revoked citation and the Admin state control. The API is the fake
// in support/chat-fake-api.ts, which follows docs/contracts/chat-api.md. It is NOT backend evidence and
// does not exercise Firebase sign-in; the real wiring is checked in the lead's local trial.
import { expect, test } from "@playwright/test";
import {
  CONV_ID,
  CSRF,
  DOC_ID,
  MSG_ID,
  installChatApi,
  sse,
} from "./support/chat-fake-api";

const box = (page: import("@playwright/test").Page) =>
  page.getByRole("textbox", { name: "Your question" });

test("m4_ac19_ask_stream_and_cite", async ({ page }) => {
  const api = await installChatApi(page, { statusReason: "ok" });
  await page.goto("/chat");
  await box(page).fill("How many leave days do I get?");
  await box(page).press("Enter");

  await expect(page.getByTestId("chat-phase")).toContainText("Searching");
  // The request is a POST with the CSRF header and the SSE accept header.
  await expect
    .poll(() => page.evaluate(() => window.__chatStreamRequest?.csrf))
    .toBe(CSRF);
  const sent = await page.evaluate(() => window.__chatStreamRequest);
  expect(sent?.accept).toBe("text/event-stream");
  expect(JSON.parse(sent?.body ?? "{}")).toEqual({
    message: "How many leave days do I get?",
  });

  // Two events in one chunk, and one event split across two chunks.
  await api.push(
    page,
    sse("searching", { conversation_id: CONV_ID, message_id: MSG_ID }) +
      sse("generating", { sources: 1 }),
  );
  await expect(page.getByTestId("chat-phase")).toContainText("Writing");
  const delta = sse("delta", { text: "You get 20 days [S1]." });
  await api.push(page, delta.slice(0, 20));
  await api.push(page, delta.slice(20));
  await expect(page.getByTestId("chat-answer")).toContainText(
    "You get 20 days.",
  );
  await api.push(
    page,
    sse("done", {
      message_id: MSG_ID,
      text: "You get 20 days [S1].",
      citations: [
        {
          label: "S1",
          document_id: DOC_ID,
          page: 3,
          title: "Leave policy",
        },
      ],
      usage_available: true,
    }),
  );
  await api.end(page);

  const link = page.getByTestId("chat-citation");
  await expect(link).toHaveAttribute("href", `/documents/${DOC_ID}?page=3`);
  await expect(page).toHaveURL(new RegExp(`/chat/${CONV_ID}$`));
  await expect(box(page)).toBeEnabled();

  await link.click();
  await expect(page).toHaveURL(new RegExp(`/documents/${DOC_ID}\\?page=3$`));
});

test("m4_ac19_stop_keeps_the_partial_text", async ({ page }) => {
  const api = await installChatApi(page);
  await page.goto("/chat");
  await box(page).fill("Tell me everything");
  await box(page).press("Enter");
  await api.push(
    page,
    sse("searching", { conversation_id: CONV_ID, message_id: MSG_ID }) +
      sse("generating", { sources: 2 }) +
      sse("delta", { text: "The first part" }),
  );
  await expect(page.getByTestId("chat-answer")).toContainText("The first part");
  await expect(box(page)).toBeDisabled();

  await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByTestId("chat-stopped")).toBeVisible();
  await expect(page.getByTestId("chat-answer")).toContainText("The first part");
  await expect
    .poll(() => page.evaluate(() => window.__chatStreamCancelled))
    .toBe(true);
  await expect(box(page)).toBeEnabled();
});

test("m4_ac19_an_error_event_fails_the_message_and_frees_the_input", async ({
  page,
}) => {
  const api = await installChatApi(page);
  await page.goto("/chat");
  await box(page).fill("A question");
  await box(page).press("Enter");
  await api.push(
    page,
    sse("searching", { conversation_id: CONV_ID, message_id: MSG_ID }) +
      sse("generating", { sources: 1 }) +
      sse("delta", { text: "Partly written" }) +
      sse("error", { code: "SOURCE_ACCESS_CHANGED", message: "internal text" }),
  );
  await expect(page.getByTestId("chat-message-failed")).toContainText(
    "access to one of the sources changed",
  );
  await expect(page.getByTestId("chat-answer")).toContainText("Partly written");
  await expect(page.getByText("internal text")).toHaveCount(0);
  await expect(box(page)).toBeEnabled();
});

test("m4_ac19_the_disabled_state_explains_itself_and_history_stays_usable", async ({
  page,
}) => {
  await installChatApi(page, {
    statusReason: "ai_disabled",
    conversations: [{ id: CONV_ID, title: "Leave policy" }],
    history: [
      {
        id: "m1",
        role: "assistant",
        content: "An earlier answer",
        status: "done",
        failure_code: null,
        created_at: "2026-11-20T09:00:00Z",
        completed_at: "2026-11-20T09:00:01Z",
        citations: [],
      },
    ],
  });
  await page.goto("/chat");
  await expect(page.getByTestId("chat-unavailable")).toContainText(
    "switched off",
  );
  await expect(box(page)).toBeDisabled();
  await page.getByRole("link", { name: "Leave policy" }).click();
  await expect(page.getByText("An earlier answer")).toBeVisible();
  await expect(box(page)).toBeDisabled();
});

test("m4_ac19_a_revoked_citation_in_history_has_no_link", async ({ page }) => {
  await installChatApi(page, {
    history: [
      {
        id: "m1",
        role: "assistant",
        content: "Saved answer [S1] [S2]",
        status: "done",
        failure_code: null,
        created_at: "2026-11-20T09:00:00Z",
        completed_at: "2026-11-20T09:00:01Z",
        citations: [
          {
            label: "S1",
            available: true,
            document_id: DOC_ID,
            page: 2,
            title: "Leave policy",
          },
          {
            label: "S2",
            available: false,
            document_id: null,
            page: null,
            title: null,
          },
        ],
      },
    ],
  });
  await page.goto(`/chat/${CONV_ID}`);
  await expect(page.getByText(/Saved answer/)).toBeVisible();
  await expect(page.getByTestId("chat-citation")).toHaveCount(1);
  await expect(page.getByTestId("chat-citation-unavailable")).toContainText(
    "Source no longer available",
  );
});

test("m4_ac27_the_admin_moves_the_ai_chat_state_with_a_confirmation_when_it_opens_chat", async ({
  page,
}) => {
  const api = await installChatApi(page, {
    kind: "admin",
    aiState: "disabled",
  });
  await page.goto("/admin/documents");
  const panel = page.getByTestId("ai-chat-control");
  await expect(panel.getByTestId("ai-chat-current")).toHaveText("Disabled");
  await expect(panel.getByTestId("ai-chat-override")).toHaveText("Off");

  await panel.getByTestId("ai-chat-set-admin_only").click();
  await expect(page.getByRole("dialog")).toContainText(
    "Open chat to more people?",
  );
  await page.getByRole("button", { name: "Yes, change it" }).click();
  await expect(panel.getByTestId("ai-chat-current")).toHaveText("Admin only");
  expect(api.putBodies).toEqual([{ state: "admin_only" }]);

  // Back to a more restrictive state: no confirmation.
  await panel.getByTestId("ai-chat-set-disabled").click();
  await expect(panel.getByTestId("ai-chat-current")).toHaveText("Disabled");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(api.putBodies).toEqual([
    { state: "admin_only" },
    { state: "disabled" },
  ]);
});

test("m4_ac27_a_non_admin_never_sees_the_ai_chat_control", async ({ page }) => {
  const api = await installChatApi(page, { kind: "registered" });
  await page.goto("/admin/documents");
  await expect(page.getByTestId("admin-not-available")).toBeVisible();
  await expect(page.getByTestId("ai-chat-control")).toHaveCount(0);
  expect(api.calls).not.toContain("GET /v1/admin/ai-chat");
});
