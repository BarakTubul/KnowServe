import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import {
  ADMIN_DELETED,
  ADMIN_LIST,
  DEPARTMENTS_LIST,
  ME,
  adminPage,
  deletedPage,
  departmentsOk,
  errorResponse,
  jsonResponse,
  makeAdminIdentity,
  makeIdentity,
  mockApi,
} from '@/test/fake-api';
import { renderApp } from '@/test/render';
import { AI_CHAT_STATES, isLessRestrictive } from './ai-chat-api';
import { AI_CHAT_CATALOGS } from './ai-chat-messages';

const GET = 'GET /v1/admin/ai-chat';
const PUT = 'PUT /v1/admin/ai-chat';

type State = 'disabled' | 'admin_only' | 'enabled';

function setting(state: State, override = false) {
  return jsonResponse(200, {
    state,
    emergency_override_active: override,
    updated_at: '2026-11-20T09:00:00Z',
    mode: 'pipeline',
    mode_updated_at: null,
  });
}

function admin(initial: State, override = false) {
  let state = initial;
  const api = mockApi({
    [ME]: () => jsonResponse(200, makeAdminIdentity({ active_department: null })),
    [DEPARTMENTS_LIST]: departmentsOk,
    [ADMIN_LIST]: () => adminPage([]),
    [ADMIN_DELETED]: () => deletedPage([]),
    [GET]: () => setting(state, override),
    [PUT]: async (request) => {
      state = ((await request.json()) as { state: State }).state;
      return setting(state, override);
    },
  });
  return api;
}

describe('FE-ADM-14 Admin AI Chat state control (M4-AC27)', () => {
  it('m4_ac27_shows_the_current_state_the_override_and_one_control_per_state', async () => {
    admin('admin_only');
    renderApp('/admin/documents');
    const panel = await screen.findByTestId('ai-chat-control');
    expect(await within(panel).findByTestId('ai-chat-current')).toHaveTextContent('Admin only');
    expect(within(panel).getByTestId('ai-chat-override')).toHaveTextContent('Off');
    for (const state of AI_CHAT_STATES) {
      expect(within(panel).getByTestId(`ai-chat-set-${state}`)).toBeInTheDocument();
    }
    // The current state's control is the pressed one and cannot be re-sent.
    expect(within(panel).getByTestId('ai-chat-set-admin_only')).toBeDisabled();
    expect(within(panel).getByTestId('ai-chat-set-admin_only')).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(within(panel).queryByTestId('ai-chat-override-note')).toBeNull();
  });

  it('fe_adm_14_an_active_emergency_override_is_shown_and_explained', async () => {
    admin('enabled', true);
    renderApp('/admin/documents');
    const panel = await screen.findByTestId('ai-chat-control');
    expect(await within(panel).findByTestId('ai-chat-override')).toHaveTextContent('On');
    expect(within(panel).getByTestId('ai-chat-override-note')).toHaveTextContent(
      'off for everyone',
    );
  });

  it('fe_adm_14_a_more_restrictive_move_applies_at_once_without_a_confirmation', async () => {
    const api = admin('enabled');
    const { user } = renderApp('/admin/documents');
    const panel = await screen.findByTestId('ai-chat-control');
    await user.click(await within(panel).findByTestId('ai-chat-set-disabled'));
    expect(screen.queryByRole('dialog')).toBeNull();
    await waitFor(() =>
      expect(within(panel).getByTestId('ai-chat-current')).toHaveTextContent('Disabled'),
    );
    expect(await api.last(PUT)?.json()).toEqual({ state: 'disabled' });
    expect(await within(panel).findByTestId('ai-chat-saved')).toHaveTextContent(
      'will stop within a few seconds',
    );
  });

  it('m4_ac27_a_less_restrictive_move_asks_first_and_cancel_changes_nothing', async () => {
    const api = admin('disabled');
    const { user } = renderApp('/admin/documents');
    const panel = await screen.findByTestId('ai-chat-control');
    await user.click(await within(panel).findByTestId('ai-chat-set-enabled'));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Open chat to more people?');
    expect(dialog).toHaveTextContent('"Disabled" to "Enabled"');
    expect(api.count(PUT)).toBe(0);
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(api.count(PUT)).toBe(0);
    expect(within(panel).getByTestId('ai-chat-current')).toHaveTextContent('Disabled');
  });

  it('m4_ac27_confirming_a_less_restrictive_move_sends_the_new_state', async () => {
    const api = admin('disabled');
    const { user } = renderApp('/admin/documents');
    const panel = await screen.findByTestId('ai-chat-control');
    await user.click(await within(panel).findByTestId('ai-chat-set-admin_only'));
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Yes, change it' }),
    );
    await waitFor(() =>
      expect(within(panel).getByTestId('ai-chat-current')).toHaveTextContent('Admin only'),
    );
    expect(await api.last(PUT)?.json()).toEqual({ state: 'admin_only' });
    expect(api.last(PUT)?.headers.get('x-csrf-token')).toBeTruthy();
  });

  it('fe_adm_14_a_failed_save_shows_a_catalog_message_and_keeps_the_old_state', async () => {
    mockApi({
      [ME]: () => jsonResponse(200, makeAdminIdentity({ active_department: null })),
      [DEPARTMENTS_LIST]: departmentsOk,
      [ADMIN_LIST]: () => adminPage([]),
      [GET]: () => setting('enabled'),
      [PUT]: () => errorResponse(503, 'DEPENDENCY_UNAVAILABLE', 'db-9 down'),
    });
    const { user } = renderApp('/admin/documents');
    const panel = await screen.findByTestId('ai-chat-control');
    await user.click(await within(panel).findByTestId('ai-chat-set-disabled'));
    const alert = await within(panel).findByTestId('ai-chat-save-error');
    expect(alert).toHaveTextContent('temporarily unavailable');
    expect(alert).not.toHaveTextContent('db-9');
    expect(within(panel).getByTestId('ai-chat-current')).toHaveTextContent('Enabled');
  });

  it('fe_adm_14_a_403_on_save_shows_a_catalog_message_and_keeps_the_old_state', async () => {
    mockApi({
      [ME]: () => jsonResponse(200, makeAdminIdentity({ active_department: null })),
      [DEPARTMENTS_LIST]: departmentsOk,
      [ADMIN_LIST]: () => adminPage([]),
      [GET]: () => setting('enabled'),
      [PUT]: () => errorResponse(403, 'FORBIDDEN', 'server words'),
    });
    const { user } = renderApp('/admin/documents');
    const panel = await screen.findByTestId('ai-chat-control');
    await user.click(await within(panel).findByTestId('ai-chat-set-admin_only'));
    const alert = await within(panel).findByTestId('ai-chat-save-error');
    expect(alert).not.toHaveTextContent('server words');
    expect(within(panel).getByTestId('ai-chat-current')).toHaveTextContent('Enabled');
  });

  it('fe_adm_14_a_failed_read_shows_a_message_with_retry', async () => {
    mockApi({
      [ME]: () => jsonResponse(200, makeAdminIdentity({ active_department: null })),
      [DEPARTMENTS_LIST]: departmentsOk,
      [ADMIN_LIST]: () => adminPage([]),
      [GET]: () => errorResponse(403, 'FORBIDDEN', 'nope'),
    });
    renderApp('/admin/documents');
    expect(await screen.findByTestId('ai-chat-load-error')).toBeInTheDocument();
    expect(screen.queryByTestId('ai-chat-set-enabled')).toBeNull();
  });

  it('m4_ac27_a_non_admin_never_sees_the_control_and_no_request_is_made', async () => {
    const api = mockApi({
      [ME]: () => jsonResponse(200, makeIdentity({ kind: 'registered', active_department: null })),
      [DEPARTMENTS_LIST]: departmentsOk,
      [GET]: () => errorResponse(403, 'FORBIDDEN'),
    });
    renderApp('/admin/documents');
    expect(await screen.findByTestId('admin-not-available')).toBeInTheDocument();
    expect(screen.queryByTestId('ai-chat-control')).toBeNull();
    expect(api.count(GET)).toBe(0);
  });

  it('m4_ac27_a_demo_visitor_never_sees_the_control', async () => {
    const api = mockApi({
      [ME]: () => jsonResponse(200, makeIdentity({ kind: 'demo', active_department: null })),
      [DEPARTMENTS_LIST]: departmentsOk,
    });
    renderApp('/admin/documents');
    expect(await screen.findByTestId('admin-not-available')).toBeInTheDocument();
    expect(screen.queryByTestId('ai-chat-control')).toBeNull();
    expect(api.count(GET)).toBe(0);
  });
});

describe('AI Chat state order and catalogs', () => {
  it('only a move toward more access counts as less restrictive', () => {
    expect(isLessRestrictive('disabled', 'admin_only')).toBe(true);
    expect(isLessRestrictive('disabled', 'enabled')).toBe(true);
    expect(isLessRestrictive('admin_only', 'enabled')).toBe(true);
    expect(isLessRestrictive('enabled', 'admin_only')).toBe(false);
    expect(isLessRestrictive('enabled', 'disabled')).toBe(false);
    expect(isLessRestrictive('admin_only', 'disabled')).toBe(false);
    expect(isLessRestrictive('enabled', 'enabled')).toBe(false);
  });

  it('English and Hebrew both name every state and the override', () => {
    for (const language of ['en', 'he'] as const) {
      const catalog = AI_CHAT_CATALOGS[language];
      for (const state of AI_CHAT_STATES) {
        expect(catalog.states[state].label).toBeTruthy();
        expect(catalog.states[state].description).toBeTruthy();
      }
      expect(catalog.overrideNote).toBeTruthy();
      expect(catalog.confirmBody('a', 'b')).toContain('a');
    }
  });
});
