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
  mockApi,
} from '@/test/fake-api';
import { renderApp } from '@/test/render';
import { LANGUAGE_STORAGE_KEY } from '@/lib/i18n/languages';
import { AI_CHAT_MODES, type AiChatMode, type AiChatState } from './ai-chat-api';
import { AI_CHAT_CATALOGS } from './ai-chat-messages';

const GET = 'GET /v1/admin/ai-chat';
const PUT = 'PUT /v1/admin/ai-chat';
const CHANGED = '2026-12-16T10:30:00Z';

function body(state: AiChatState, mode: AiChatMode, modeUpdatedAt: string | null) {
  return {
    state,
    emergency_override_active: false,
    updated_at: '2026-11-20T09:00:00Z',
    mode,
    mode_updated_at: modeUpdatedAt,
  };
}

/** A stateful fake of the setting: a PUT sets what it carries and leaves the rest alone. */
function admin(initial: AiChatMode, modeUpdatedAt: string | null = CHANGED) {
  let state: AiChatState = 'enabled';
  let mode = initial;
  let changed = modeUpdatedAt;
  return mockApi({
    [ME]: () => jsonResponse(200, makeAdminIdentity({ active_department: null })),
    [DEPARTMENTS_LIST]: departmentsOk,
    [ADMIN_LIST]: () => adminPage([]),
    [ADMIN_DELETED]: () => deletedPage([]),
    [GET]: () => jsonResponse(200, body(state, mode, changed)),
    [PUT]: async (request) => {
      const sent = (await request.json()) as { state?: AiChatState; mode?: AiChatMode };
      if (sent.state) state = sent.state;
      if (sent.mode) {
        mode = sent.mode;
        changed = '2026-12-17T08:00:00Z';
      }
      return jsonResponse(200, body(state, mode, changed));
    },
  });
}

function failing(status: number, code: string) {
  return mockApi({
    [ME]: () => jsonResponse(200, makeAdminIdentity({ active_department: null })),
    [DEPARTMENTS_LIST]: departmentsOk,
    [ADMIN_LIST]: () => adminPage([]),
    [ADMIN_DELETED]: () => deletedPage([]),
    [GET]: () => jsonResponse(200, body('enabled', 'pipeline', CHANGED)),
    [PUT]: () => errorResponse(status, code, 'raw server words'),
  });
}

const en = AI_CHAT_CATALOGS.en.mode;
const he = AI_CHAT_CATALOGS.he.mode;

describe('FE-ADM-15 Admin chat mode control (M6-AC13)', () => {
  it('m6_ac13_shows_the_current_mode_its_explanation_and_when_it_last_changed', async () => {
    admin('conversational_admins');
    renderApp('/admin/documents');
    const section = await screen.findByTestId('ai-chat-mode');
    expect(within(section).getByTestId('ai-chat-mode-current')).toHaveTextContent(
      'Conversational, Admins only',
    );
    expect(within(section).getByTestId('ai-chat-mode-current')).toHaveAttribute(
      'data-mode',
      'conversational_admins',
    );
    // The date is shown in the reader's own time zone; only the year is fixed across zones.
    expect(within(section).getByTestId('ai-chat-mode-updated')).toHaveTextContent('2026');
    for (const mode of AI_CHAT_MODES) {
      const button = within(section).getByTestId(`ai-chat-mode-set-${mode}`);
      // Each control is explained by its own description.
      expect(button).toHaveAccessibleDescription(en.modes[mode].description);
    }
    const current = within(section).getByTestId('ai-chat-mode-set-conversational_admins');
    expect(current).toBeDisabled();
    expect(current).toHaveAttribute('aria-pressed', 'true');
  });

  it('m6_ac13_a_mode_never_changed_says_so', async () => {
    admin('pipeline', null);
    renderApp('/admin/documents');
    const section = await screen.findByTestId('ai-chat-mode');
    expect(within(section).getByTestId('ai-chat-mode-current')).toHaveTextContent(
      'Search every question',
    );
    expect(within(section).getByTestId('ai-chat-mode-updated')).toHaveTextContent(en.neverChanged);
  });

  it('m6_ac13_a_change_asks_first_says_it_applies_from_the_next_message_and_cancel_sends_nothing', async () => {
    const api = admin('pipeline');
    const { user } = renderApp('/admin/documents');
    const section = await screen.findByTestId('ai-chat-mode');
    await user.click(within(section).getByTestId('ai-chat-mode-set-conversational_all'));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(en.confirmTitle);
    expect(dialog).toHaveTextContent('"Search every question" to "Conversational, everyone"');
    expect(dialog).toHaveTextContent('applies from the next message');
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(api.count(PUT)).toBe(0);
    expect(within(section).getByTestId('ai-chat-mode-current')).toHaveTextContent(
      'Search every question',
    );
  });

  it('m6_ac13_confirming_sends_only_the_mode_with_the_csrf_header_and_shows_the_new_mode', async () => {
    const api = admin('pipeline');
    const { user } = renderApp('/admin/documents');
    const section = await screen.findByTestId('ai-chat-mode');
    await user.click(within(section).getByTestId('ai-chat-mode-set-conversational_admins'));
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: en.confirm }),
    );
    await waitFor(() =>
      expect(within(section).getByTestId('ai-chat-mode-current')).toHaveTextContent(
        'Conversational, Admins only',
      ),
    );
    // CHAT-20: the mode alone, so the state set above is never re-sent by this control.
    expect(await api.last(PUT)?.json()).toEqual({ mode: 'conversational_admins' });
    expect(api.last(PUT)?.headers.get('x-csrf-token')).toBeTruthy();
    expect(within(section).getByTestId('ai-chat-mode-saved')).toHaveTextContent(en.saved);
    // The state control is untouched.
    expect(screen.getByTestId('ai-chat-current')).toHaveTextContent('Enabled');
  });

  it('m6_ac13_moving_back_to_the_pipeline_also_asks_first', async () => {
    const api = admin('conversational_all');
    const { user } = renderApp('/admin/documents');
    const section = await screen.findByTestId('ai-chat-mode');
    await user.click(within(section).getByTestId('ai-chat-mode-set-pipeline'));
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: en.confirm }),
    );
    await waitFor(() =>
      expect(within(section).getByTestId('ai-chat-mode-current')).toHaveTextContent(
        'Search every question',
      ),
    );
    expect(await api.last(PUT)?.json()).toEqual({ mode: 'pipeline' });
  });

  it.each([
    [503, 'DEPENDENCY_UNAVAILABLE'],
    [403, 'FORBIDDEN'],
    [422, 'VALIDATION_ERROR'],
  ])(
    'm6_ac13_a_%i_on_save_shows_a_catalog_message_and_keeps_the_old_mode',
    async (status, code) => {
      failing(status, code);
      const { user } = renderApp('/admin/documents');
      const section = await screen.findByTestId('ai-chat-mode');
      await user.click(within(section).getByTestId('ai-chat-mode-set-conversational_all'));
      await user.click(
        within(await screen.findByRole('dialog')).getByRole('button', { name: en.confirm }),
      );
      const alert = await within(section).findByTestId('ai-chat-mode-save-error');
      expect(alert).not.toHaveTextContent('raw server words');
      expect(alert.textContent).not.toBe('');
      expect(within(section).getByTestId('ai-chat-mode-current')).toHaveTextContent(
        'Search every question',
      );
      expect(within(section).queryByTestId('ai-chat-mode-saved')).toBeNull();
    },
  );

  it('m6_ac13_the_mode_control_is_in_hebrew_right_to_left_when_hebrew_is_chosen', async () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, 'he');
    admin('pipeline');
    const { user } = renderApp('/admin/documents');
    const section = await screen.findByTestId('ai-chat-mode');
    expect(document.documentElement).toHaveAttribute('dir', 'rtl');
    expect(within(section).getByRole('heading', { name: he.title })).toBeInTheDocument();
    expect(within(section).getByTestId('ai-chat-mode-current')).toHaveTextContent(
      he.modes.pipeline.label,
    );
    await user.click(within(section).getByTestId('ai-chat-mode-set-conversational_admins'));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(he.confirmTitle);
    expect(dialog).toHaveTextContent('מההודעה הבאה');
  });
});

describe('Chat mode catalogs', () => {
  it('m6_ac13_english_and_hebrew_name_and_explain_every_mode', () => {
    for (const language of ['en', 'he'] as const) {
      const catalog = AI_CHAT_CATALOGS[language].mode;
      for (const mode of AI_CHAT_MODES) {
        expect(catalog.modes[mode].label).toBeTruthy();
        expect(catalog.modes[mode].description).toBeTruthy();
      }
      expect(catalog.confirmBody('a', 'b')).toContain('"a"');
      expect(catalog.saved).toBeTruthy();
    }
    expect(AI_CHAT_MODES).toEqual(['pipeline', 'conversational_admins', 'conversational_all']);
  });
});
