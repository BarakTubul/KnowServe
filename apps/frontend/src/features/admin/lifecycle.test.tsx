import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import {
  ADMIN_DELETED,
  ADMIN_LIST,
  DEPARTMENTS,
  DEPARTMENTS_LIST,
  ME,
  adminDocKey,
  adminPage,
  deletedPage,
  departmentsOk,
  errorResponse,
  jsonResponse,
  makeAdminDocument,
  makeAdminIdentity,
  makeDeletedDocument,
  makeReplacedDocument,
  mockApi,
  type Handler,
} from '@/test/fake-api';
import { stubEventSource } from '@/test/fake-event-source';
import { renderApp } from '@/test/render';
import { LANGUAGE_STORAGE_KEY } from '@/lib/i18n/languages';
import { ADMIN_ERROR_CATALOGS } from './admin-error-messages';
import { LIFECYCLE_CATALOGS, formatDay, formatDeadline } from './lifecycle-messages';

const [A, B] = DEPARTMENTS;
if (!A || !B) throw new Error('fixture needs departments');

const en = LIFECYCLE_CATALOGS.en;
const he = LIFECYCLE_CATALOGS.he;

const OLD_REVISION = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';
const NEW_REVISION = 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee';

const ready = makeAdminDocument({
  document_id: '55555555-0000-4000-8000-000000000001',
  title: 'Ready doc',
  can_replace: true,
});
const readyLocked = makeAdminDocument({
  document_id: '55555555-0000-4000-8000-000000000002',
  title: 'Locked doc',
  can_replace: false,
});
/** The replacement of `ready` in flight: the status describes the new revision, users see the old. */
const replacing = makeAdminDocument({
  ...ready,
  revision_id: NEW_REVISION,
  current_revision_id: OLD_REVISION,
  status: 'processing',
  phase: 'extracting',
  delivery_state: 'processing',
  can_replace: false,
});
const replaced = makeReplacedDocument({
  document_id: '55555555-0000-4000-8000-000000000003',
  title: 'Replaced doc',
});
const replaceKey = adminDocKey('POST', ready.document_id, '/replace');
const rollbackKey = adminDocKey('POST', replaced.document_id, '/rollback');

function base(routes: Record<string, Handler>) {
  return mockApi({
    [ME]: () => jsonResponse(200, makeAdminIdentity({ active_department: null })),
    [DEPARTMENTS_LIST]: departmentsOk,
    'GET /v1/admin/ai-chat': () =>
      jsonResponse(200, { state: 'disabled', emergency_override_active: false, updated_at: null }),
    [ADMIN_DELETED]: () => deletedPage([]),
    ...routes,
  });
}

function row(title: string) {
  const element = screen
    .getAllByTestId('admin-document')
    .find((item) => within(item).queryByText(title) !== null);
  if (!element) throw new Error(`no row for ${title}`);
  return within(element);
}

function pdf(name = 'v2.pdf') {
  return new File([new Uint8Array(64).fill(65)], name, { type: 'application/pdf' });
}

beforeEach(() => {
  stubEventSource();
});

describe('FE-ADM-12 replace version of a ready document (M5-AC16)', () => {
  it('fe_adm_12_replace_version_is_offered_only_where_the_server_sends_can_replace', async () => {
    base({ [ADMIN_LIST]: () => adminPage([ready, readyLocked]) });
    renderApp('/admin/documents');
    await screen.findByText('Ready doc');
    expect(row('Ready doc').getByRole('button', { name: 'Replace version' })).toBeInTheDocument();
    expect(row('Ready doc').queryByRole('button', { name: 'Replace file' })).toBeNull();
    expect(row('Locked doc').queryByRole('button', { name: /Replace/ })).toBeNull();
    expect(screen.queryByTestId('replacement-processing')).toBeNull();
  });

  it('fe_adm_12_the_dialog_says_the_current_version_stays_live_and_the_row_then_says_users_still_see_it', async () => {
    let sent = false;
    const api = base({
      [ADMIN_LIST]: () => adminPage([sent ? replacing : ready]),
      [replaceKey]: () => {
        sent = true;
        return jsonResponse(202, replacing);
      },
    });
    const { user } = renderApp('/admin/documents');
    await screen.findByText('Ready doc');
    await user.click(row('Ready doc').getByRole('button', { name: 'Replace version' }));
    const dialog = within(await screen.findByRole('dialog', { name: en.replace.title }));
    expect(dialog.getByTestId('replace-notice')).toHaveTextContent(en.replace.notice);
    expect(dialog.getByTestId('replace-notice')).toHaveTextContent('stays live');

    fireEvent.change(dialog.getByLabelText(en.replace.fileLabel), {
      target: { files: [pdf()] },
    });
    await user.click(dialog.getByRole('button', { name: en.replace.submit }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(api.count(replaceKey)).toBe(1);
    expect(api.last(replaceKey)!.headers.get('X-CSRF-Token')).toBe('csrf-token-from-api');

    expect(await row('Ready doc').findByTestId('replacement-processing')).toHaveTextContent(
      en.replacementProcessing,
    );
    expect(row('Ready doc').getByTestId('status-badge-processing')).toBeInTheDocument();
  });

  it('fe_adm_12_a_first_upload_in_processing_shows_no_replacement_notice', async () => {
    const firstUpload = makeAdminDocument({ title: 'New doc', status: 'processing' });
    base({ [ADMIN_LIST]: () => adminPage([firstUpload]) });
    renderApp('/admin/documents');
    await screen.findByText('New doc');
    expect(screen.queryByTestId('replacement-processing')).toBeNull();
  });

  it('fe_adm_12_a_failed_replacement_says_users_still_see_the_current_version', async () => {
    const failedCandidate = makeAdminDocument({
      ...ready,
      revision_id: NEW_REVISION,
      current_revision_id: OLD_REVISION,
      status: 'failed',
      failure_code: 'INVALID_PDF',
      delivery_state: 'failed',
      can_retry: true,
      can_replace: true,
    });
    base({ [ADMIN_LIST]: () => adminPage([failedCandidate]) });
    renderApp('/admin/documents');
    await screen.findByText('Ready doc');
    expect(row('Ready doc').getByTestId('replacement-failed')).toHaveTextContent(
      en.replacementFailed,
    );
    expect(row('Ready doc').getByTestId('failure-reason')).toBeInTheDocument();
    expect(row('Ready doc').getByRole('button', { name: 'Replace version' })).toBeInTheDocument();
  });

  it('fe_adm_12_a_409_shows_the_catalog_message_and_the_row_stays_ready', async () => {
    base({
      [ADMIN_LIST]: () => adminPage([ready]),
      [replaceKey]: () => errorResponse(409, 'DOCUMENT_NOT_REPLACEABLE', 'raw server text'),
    });
    const { user } = renderApp('/admin/documents');
    await screen.findByText('Ready doc');
    await user.click(row('Ready doc').getByRole('button', { name: 'Replace version' }));
    const dialog = within(await screen.findByRole('dialog'));
    fireEvent.change(dialog.getByLabelText(en.replace.fileLabel), { target: { files: [pdf()] } });
    await user.click(dialog.getByRole('button', { name: en.replace.submit }));
    const alert = await dialog.findByTestId('replace-error');
    expect(alert).toHaveTextContent(ADMIN_ERROR_CATALOGS.en.DOCUMENT_NOT_REPLACEABLE);
    expect(alert).not.toHaveTextContent('raw server text');
    expect(row('Ready doc').getByTestId('status-badge-ready')).toBeInTheDocument();
  });

  it('fe_adm_12_the_notices_are_in_hebrew_when_hebrew_is_chosen', async () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, 'he');
    base({ [ADMIN_LIST]: () => adminPage([replacing]) });
    renderApp('/admin/documents');
    expect(await screen.findByTestId('replacement-processing')).toHaveTextContent(
      he.replacementProcessing,
    );
    expect(document.documentElement).toHaveAttribute('dir', 'rtl');
  });
});

describe('M5 rollback to the previous version (M5-AC16)', () => {
  it('m5_ac16_rollback_is_offered_only_with_can_rollback_and_shows_its_deadline', async () => {
    const notAllowed = makeReplacedDocument({
      document_id: '55555555-0000-4000-8000-000000000004',
      title: 'Busy doc',
      can_rollback: false,
    });
    base({ [ADMIN_LIST]: () => adminPage([replaced, notAllowed, ready]) });
    renderApp('/admin/documents');
    await screen.findByText('Replaced doc');
    const deadline = formatDeadline(replaced.previous_revision!.rollback_until, 'en');
    expect(row('Replaced doc').getByTestId('rollback-until')).toHaveTextContent(
      en.rollbackUntil(deadline),
    );
    expect(
      row('Replaced doc').getByRole('button', { name: en.restorePrevious }),
    ).toBeInTheDocument();
    expect(row('Busy doc').queryByRole('button', { name: en.restorePrevious })).toBeNull();
    expect(row('Busy doc').queryByTestId('rollback-until')).toBeNull();
    expect(row('Ready doc').queryByRole('button', { name: en.restorePrevious })).toBeNull();
  });

  it('m5_ac16_cancel_sends_nothing_and_confirm_posts_the_previous_revision_then_refreshes', async () => {
    let rolledBack = false;
    const after = makeAdminDocument({
      ...replaced,
      revision_id: OLD_REVISION,
      current_revision_id: OLD_REVISION,
      can_rollback: false,
      previous_revision: null,
    });
    const api = base({
      [ADMIN_LIST]: () => adminPage([rolledBack ? after : replaced]),
      [rollbackKey]: () => {
        rolledBack = true;
        return jsonResponse(200, after);
      },
    });
    const { user } = renderApp('/admin/documents');
    await screen.findByText('Replaced doc');

    const opener = row('Replaced doc').getByRole('button', { name: en.restorePrevious });
    await user.click(opener);
    let dialog = within(await screen.findByRole('dialog', { name: en.rollback.title }));
    expect(dialog.getByTestId('rollback-deadline')).toHaveTextContent(
      en.rollback.deadline(formatDeadline(replaced.previous_revision!.rollback_until, 'en')),
    );
    await user.click(dialog.getByRole('button', { name: en.rollback.cancel }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
    expect(api.count(rollbackKey)).toBe(0);

    await user.click(opener);
    dialog = within(await screen.findByRole('dialog', { name: en.rollback.title }));
    await user.click(dialog.getByRole('button', { name: en.rollback.confirm }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(api.count(rollbackKey)).toBe(1);
    const request = api.last(rollbackKey)!;
    expect(await request.json()).toEqual({ revision_id: OLD_REVISION });
    expect(request.headers.get('X-CSRF-Token')).toBe('csrf-token-from-api');
    await waitFor(() =>
      expect(row('Replaced doc').queryByRole('button', { name: en.restorePrevious })).toBeNull(),
    );
  });

  it('m5_ac16_rollback_not_available_shows_the_catalog_message_and_refetches_the_list', async () => {
    const api = base({
      [ADMIN_LIST]: () => adminPage([replaced]),
      [rollbackKey]: () => errorResponse(409, 'ROLLBACK_NOT_AVAILABLE', 'raw server text'),
    });
    const { user } = renderApp('/admin/documents');
    await screen.findByText('Replaced doc');
    const listCalls = api.count(ADMIN_LIST);
    await user.click(row('Replaced doc').getByRole('button', { name: en.restorePrevious }));
    const dialog = within(await screen.findByRole('dialog'));
    await user.click(dialog.getByRole('button', { name: en.rollback.confirm }));
    const alert = await dialog.findByTestId('rollback-error');
    expect(alert).toHaveTextContent(ADMIN_ERROR_CATALOGS.en.ROLLBACK_NOT_AVAILABLE);
    expect(alert).not.toHaveTextContent('raw server text');
    await waitFor(() => expect(api.count(ADMIN_LIST)).toBeGreaterThan(listCalls));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('m5_ac16_another_rollback_error_uses_the_catalog_and_the_generic_fallback', async () => {
    base({
      [ADMIN_LIST]: () => adminPage([replaced]),
      [rollbackKey]: () => errorResponse(500, 'SOMETHING_NEW', 'trace text'),
    });
    const { user } = renderApp('/admin/documents');
    await screen.findByText('Replaced doc');
    await user.click(row('Replaced doc').getByRole('button', { name: en.restorePrevious }));
    const dialog = within(await screen.findByRole('dialog'));
    await user.click(dialog.getByRole('button', { name: en.rollback.confirm }));
    const alert = await dialog.findByTestId('rollback-error');
    expect(alert).toHaveTextContent(ADMIN_ERROR_CATALOGS.en.generic);
    expect(alert).not.toHaveTextContent('trace text');
  });

  it('m5_ac16_the_rollback_dialog_is_in_hebrew_when_hebrew_is_chosen', async () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, 'he');
    base({ [ADMIN_LIST]: () => adminPage([replaced]) });
    const { user } = renderApp('/admin/documents');
    await screen.findByText('Replaced doc');
    await user.click(row('Replaced doc').getByRole('button', { name: he.restorePrevious }));
    const dialog = within(await screen.findByRole('dialog', { name: he.rollback.title }));
    expect(dialog.getByRole('button', { name: he.rollback.confirm })).toBeInTheDocument();
    expect(dialog.getByTestId('rollback-deadline')).toHaveTextContent(
      he.rollback.deadline(formatDeadline(replaced.previous_revision!.rollback_until, 'he')),
    );
  });
});

describe('FE-ADM-08 delete with the restore window and Recently deleted (M5-AC16)', () => {
  it('fe_adm_08_the_dialog_states_the_7_day_restore_window_and_a_delete_refreshes_both_lists', async () => {
    let deleted = false;
    const gone = makeDeletedDocument({
      document_id: ready.document_id,
      title: 'Ready doc',
      filename: ready.filename,
    });
    const api = base({
      [ADMIN_LIST]: () => adminPage(deleted ? [] : [ready]),
      [ADMIN_DELETED]: () => deletedPage(deleted ? [gone] : []),
      [adminDocKey('DELETE', ready.document_id)]: () => {
        deleted = true;
        return new Response(null, { status: 204 });
      },
    });
    const { user } = renderApp('/admin/documents');
    await screen.findByText('Ready doc');
    expect(await screen.findByTestId('deleted-empty')).toHaveTextContent(en.deleted.empty);

    await user.click(row('Ready doc').getByRole('button', { name: 'Delete' }));
    const dialog = within(await screen.findByRole('dialog', { name: en.remove.title }));
    expect(dialog.getByTestId('delete-restore-window')).toHaveTextContent(
      'You can restore it from "Recently deleted" for 7 days.',
    );
    await user.click(dialog.getByRole('button', { name: en.remove.confirm }));
    expect(await screen.findByTestId('admin-empty')).toBeInTheDocument();
    expect(api.count(adminDocKey('DELETE', ready.document_id))).toBe(1);
    const recent = within(screen.getByTestId('recently-deleted'));
    expect(await recent.findByText('Ready doc')).toBeInTheDocument();
    expect(api.count(ADMIN_DELETED)).toBe(2);
  });

  it('fe_adm_08_the_delete_dialog_is_in_hebrew_when_hebrew_is_chosen', async () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, 'he');
    base({ [ADMIN_LIST]: () => adminPage([ready]) });
    const { user } = renderApp('/admin/documents');
    await screen.findByText('Ready doc');
    await user.click(row('Ready doc').getByRole('button', { name: 'Delete' }));
    const dialog = within(await screen.findByRole('dialog', { name: he.remove.title }));
    expect(dialog.getByTestId('delete-restore-window')).toHaveTextContent(
      he.remove.restoreWindow(7),
    );
    expect(dialog.getByRole('button', { name: he.remove.cancel })).toBeInTheDocument();
  });

  it('fe_adm_08_recently_deleted_lists_title_owner_deleted_date_and_removal_date', async () => {
    const travel = makeDeletedDocument({ owner_department: B });
    base({
      [ADMIN_LIST]: () => adminPage([]),
      [ADMIN_DELETED]: () => deletedPage([travel]),
    });
    renderApp('/admin/documents');
    const section = within(await screen.findByTestId('recently-deleted'));
    expect(section.getByRole('heading', { name: en.deleted.title })).toBeInTheDocument();
    const item = within(await section.findByTestId('deleted-document'));
    expect(item.getByText('Travel policy')).toBeInTheDocument();
    expect(item.getByText('travel-policy.pdf')).toBeInTheDocument();
    expect(item.getByText(new RegExp(`Owner: ${B.name}`, 'u')).textContent).toContain(
      en.deleted.deletedOn(formatDay(travel.deleted_at, 'en')),
    );
    expect(item.getByTestId('deleted-removed-on')).toHaveTextContent(
      en.deleted.removedOn(formatDay(travel.purge_after, 'en')),
    );
  });

  it('fe_adm_08_restore_posts_refreshes_both_lists_and_confirms', async () => {
    let restored = false;
    const travel = makeDeletedDocument();
    const back = makeAdminDocument({
      document_id: travel.document_id,
      title: travel.title,
      filename: travel.filename,
    });
    const restoreKey = adminDocKey('POST', travel.document_id, '/restore');
    const api = base({
      [ADMIN_LIST]: () => adminPage(restored ? [back] : []),
      [ADMIN_DELETED]: () => deletedPage(restored ? [] : [travel]),
      [restoreKey]: () => {
        restored = true;
        return jsonResponse(200, back);
      },
    });
    const { user } = renderApp('/admin/documents');
    const section = within(await screen.findByTestId('recently-deleted'));
    await user.click(
      await section.findByRole('button', { name: en.deleted.restoreLabel('Travel policy') }),
    );
    expect(await section.findByTestId('restored-notice')).toHaveTextContent(
      en.deleted.restored('Travel policy'),
    );
    expect(await section.findByTestId('deleted-empty')).toBeInTheDocument();
    expect(await screen.findByTestId('admin-document')).toHaveTextContent('Travel policy');
    expect(api.count(restoreKey)).toBe(1);
    expect(api.last(restoreKey)!.headers.get('X-CSRF-Token')).toBe('csrf-token-from-api');
  });

  it('fe_adm_08_a_restore_after_the_sweep_shows_the_catalog_message', async () => {
    const travel = makeDeletedDocument();
    let swept = false;
    base({
      [ADMIN_LIST]: () => adminPage([]),
      // After the failed restore the refetch no longer lists it: the sweep removed it.
      [ADMIN_DELETED]: () => deletedPage(swept ? [] : [travel]),
      [adminDocKey('POST', travel.document_id, '/restore')]: () => {
        swept = true;
        return errorResponse(404, 'DOCUMENT_NOT_FOUND', 'raw');
      },
    });
    const { user } = renderApp('/admin/documents');
    const section = within(await screen.findByTestId('recently-deleted'));
    await user.click(
      await section.findByRole('button', { name: en.deleted.restoreLabel('Travel policy') }),
    );
    // The message stays visible although the row is gone.
    expect(await section.findByTestId('restore-error')).toHaveTextContent(
      ADMIN_ERROR_CATALOGS.en.DOCUMENT_NOT_FOUND,
    );
    expect(await section.findByTestId('deleted-empty')).toBeInTheDocument();
    expect(section.getByTestId('restore-error')).toBeInTheDocument();
  });

  it('fe_adm_08_a_deleted_list_error_shows_the_catalog_message_and_can_be_retried', async () => {
    let fail = true;
    base({
      [ADMIN_LIST]: () => adminPage([]),
      [ADMIN_DELETED]: () => (fail ? errorResponse(403, 'FORBIDDEN', 'raw') : deletedPage([])),
    });
    const { user } = renderApp('/admin/documents');
    const error = await screen.findByTestId('deleted-list-error');
    expect(error).toHaveTextContent(ADMIN_ERROR_CATALOGS.en.FORBIDDEN);
    fail = false;
    await user.click(within(error).getByRole('button', { name: en.deleted.retry }));
    expect(await screen.findByTestId('deleted-empty')).toBeInTheDocument();
  });

  it('fe_adm_08_recently_deleted_is_in_hebrew_when_hebrew_is_chosen', async () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, 'he');
    const travel = makeDeletedDocument();
    base({
      [ADMIN_LIST]: () => adminPage([]),
      [ADMIN_DELETED]: () => deletedPage([travel]),
    });
    renderApp('/admin/documents');
    const section = within(await screen.findByTestId('recently-deleted'));
    expect(section.getByRole('heading', { name: he.deleted.title })).toBeInTheDocument();
    expect(await section.findByTestId('deleted-removed-on')).toHaveTextContent(
      he.deleted.removedOn(formatDay(travel.purge_after, 'he')),
    );
    expect(
      section.getByRole('button', { name: he.deleted.restoreLabel('Travel policy') }),
    ).toBeInTheDocument();
  });
});

describe('M6-AC21 Recently deleted pages past 100 documents (FE-ADM-08)', () => {
  const deletedDocs = (count: number, from = 0) =>
    Array.from({ length: count }, (_, index) => {
      const n = String(from + index).padStart(12, '0');
      return makeDeletedDocument({
        document_id: `dddddddd-dddd-4ddd-8ddd-${n}`,
        title: `Deleted ${from + index}`,
      });
    });

  function pagedDeleted(
    first: ReturnType<typeof deletedDocs>,
    second: ReturnType<typeof deletedDocs>,
  ) {
    return (request: Request) => {
      const query = new URL(request.url).searchParams;
      expect(query.get('limit')).toBe('100');
      return query.get('cursor') === 'page-2'
        ? deletedPage(second)
        : deletedPage(first, second.length > 0 ? 'page-2' : null);
    };
  }

  it('m6_ac21_fe_adm_08_exactly_100_deleted_documents_show_no_load_more', async () => {
    const api = base({
      [ADMIN_LIST]: () => adminPage([]),
      [ADMIN_DELETED]: pagedDeleted(deletedDocs(100), []),
    });
    renderApp('/admin/documents');
    const section = within(await screen.findByTestId('recently-deleted'));
    await waitFor(() => expect(section.getAllByTestId('deleted-document')).toHaveLength(100));
    expect(section.queryByTestId('deleted-load-more')).not.toBeInTheDocument();
    expect(api.count(ADMIN_DELETED)).toBe(1);
  });

  it('m6_ac21_fe_adm_08_the_101st_deleted_document_appears_after_load_more', async () => {
    const api = base({
      [ADMIN_LIST]: () => adminPage([]),
      [ADMIN_DELETED]: pagedDeleted(deletedDocs(100), deletedDocs(1, 100)),
    });
    const { user } = renderApp('/admin/documents');
    const section = within(await screen.findByTestId('recently-deleted'));
    await waitFor(() => expect(section.getAllByTestId('deleted-document')).toHaveLength(100));
    expect(section.queryByText('Deleted 100')).not.toBeInTheDocument();

    await user.click(section.getByRole('button', { name: en.deleted.loadMore }));

    await waitFor(() => expect(section.getAllByTestId('deleted-document')).toHaveLength(101));
    expect(section.getByText('Deleted 100')).toBeInTheDocument();
    expect(section.queryByTestId('deleted-load-more')).not.toBeInTheDocument();
    const cursors = api.calls
      .filter((call) => call.key === ADMIN_DELETED)
      .map((call) => new URL(call.request.url).searchParams.get('cursor'));
    expect(cursors).toEqual([null, 'page-2']);
  });

  it('m6_ac21_fe_adm_08_load_more_is_in_hebrew_when_hebrew_is_chosen', async () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, 'he');
    base({
      [ADMIN_LIST]: () => adminPage([]),
      [ADMIN_DELETED]: pagedDeleted(deletedDocs(100), deletedDocs(1, 100)),
    });
    const { user } = renderApp('/admin/documents');
    const section = within(await screen.findByTestId('recently-deleted'));
    const more = await section.findByRole('button', { name: he.deleted.loadMore });
    await user.click(more);
    await waitFor(() => expect(section.getAllByTestId('deleted-document')).toHaveLength(101));
  });
});
