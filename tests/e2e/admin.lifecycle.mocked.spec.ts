// M5 Admin lifecycle in a real browser against a MOCKED API (M5-AC16; FE-ADM-08, FE-ADM-12):
// replace a ready document, roll back, delete and restore. The API is the stateful page.route fake
// in support/admin-fake-api.ts, which follows docs/contracts/admin-api.md. It is NOT backend
// evidence: the backend rules are covered by the M5 integration tests.
import { expect, test, type Page } from "@playwright/test";
import { installAdminApi } from "./support/admin-fake-api";

const PDF = (name: string) => ({
  name,
  mimeType: "application/pdf",
  buffer: Buffer.from("%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"),
});

async function uploadReady(page: Page, title: string) {
  await page.getByRole("button", { name: "Upload a document" }).click();
  const form = page.getByTestId("upload-form");
  await form.getByLabel("PDF file").setInputFiles(PDF("policy.pdf"));
  await form.getByLabel("Title").fill(title);
  await form.getByRole("button", { name: "Upload" }).click();
  await expect(form.getByTestId("upload-success")).toBeVisible();
  const row = page.getByTestId("admin-document").filter({ hasText: title });
  await expect(row.getByTestId("status-badge-ready")).toBeVisible();
  return row;
}

test("m5_ac16_replace_a_ready_document_then_roll_back", async ({ page }) => {
  const api = await installAdminApi(page);
  await page.goto("/admin/documents");
  const row = await uploadReady(page, "Travel policy");
  const first = api.docs[0]?.current_revision_id;
  expect(first).toBeTruthy();

  // A ready document offers "Replace version"; the dialog says the current version stays live.
  await expect(row.getByRole("button", { name: "Replace file" })).toHaveCount(
    0,
  );
  await row.getByRole("button", { name: "Replace version" }).click();
  const dialog = page.getByRole("dialog", { name: "Replace version" });
  await expect(dialog.getByTestId("replace-notice")).toContainText(
    "current version stays live",
  );
  await dialog.getByLabel("New PDF file").setInputFiles(PDF("travel-v2.pdf"));
  await dialog.getByRole("button", { name: "Replace version" }).click();
  await expect(dialog).toBeHidden();

  // The new version became current; the previous one can be restored with a deadline.
  await expect(row.getByTestId("status-badge-ready")).toBeVisible();
  await expect(row.getByTestId("rollback-until")).toBeVisible();
  const second = api.docs[0]?.current_revision_id;
  expect(second).toBeTruthy();
  expect(second).not.toBe(first);

  await row.getByRole("button", { name: "Restore previous version" }).click();
  const confirm = page.getByRole("dialog", {
    name: "Restore the previous version?",
  });
  await expect(confirm.getByTestId("rollback-deadline")).toBeVisible();
  await confirm
    .getByRole("button", { name: "Restore previous version" })
    .click();
  await expect(confirm).toBeHidden();

  await expect(row.getByTestId("rollback-until")).toHaveCount(0);
  await expect(
    row.getByRole("button", { name: "Restore previous version" }),
  ).toHaveCount(0);
  expect(api.docs[0]?.current_revision_id).toBe(first);
  expect(api.calls).toContain(
    `POST /v1/admin/documents/${api.docs[0]?.document_id}/rollback`,
  );
});

test("m5_ac16_delete_shows_the_restore_window_and_restore_brings_it_back", async ({
  page,
}) => {
  const api = await installAdminApi(page);
  await page.goto("/admin/documents");
  const row = await uploadReady(page, "Expense rules");
  const deletedPanel = page.getByTestId("recently-deleted");
  await expect(deletedPanel.getByTestId("deleted-empty")).toBeVisible();

  await row.getByRole("button", { name: "Delete" }).click();
  const dialog = page.getByRole("dialog", { name: "Delete document" });
  await expect(dialog.getByTestId("delete-restore-window")).toContainText(
    "7 days",
  );
  await dialog.getByRole("button", { name: "Delete" }).click();
  await expect(dialog).toBeHidden();

  // Gone from the list, shown under "Recently deleted" with the removal date.
  await expect(
    page.getByTestId("admin-document").filter({ hasText: "Expense rules" }),
  ).toHaveCount(0);
  const entry = deletedPanel
    .getByTestId("deleted-document")
    .filter({ hasText: "Expense rules" });
  await expect(entry).toBeVisible();
  await expect(entry.getByTestId("deleted-removed-on")).toBeVisible();

  await entry.getByRole("button", { name: 'Restore "Expense rules"' }).click();
  await expect(deletedPanel.getByTestId("restored-notice")).toContainText(
    "Expense rules",
  );
  await expect(
    page
      .getByTestId("admin-document")
      .filter({ hasText: "Expense rules" })
      .getByTestId("status-badge-ready"),
  ).toBeVisible();
  await expect(deletedPanel.getByTestId("deleted-empty")).toBeVisible();
  expect(api.deleted).toHaveLength(0);
});
