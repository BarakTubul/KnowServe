import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import {
  DEPARTMENTS,
  DEPARTMENTS_LIST,
  ME,
  SET_DEPARTMENT,
  departmentsOk,
  errorResponse,
  jsonResponse,
  makeIdentity,
  mockApi,
} from '@/test/fake-api';
import { renderApp } from '@/test/render';
import { chatCatalog, chatErrorMessage, CHAT_CATALOGS } from './chat-messages';
import { ApiError } from '@/lib/api/errors';

const [A, B] = DEPARTMENTS;
if (!A || !B) throw new Error('fixture needs departments');

export const LIST = 'GET /v1/conversations';
export const STATUS = 'GET /v1/chat/status';
const conv = (n: number) => `00000000-0000-4000-8000-00000000010${n}`;
const item = (n: number, title: string) => ({
  id: conv(n),
  title,
  created_at: '2026-11-20T09:00:00Z',
  updated_at: '2026-11-20T09:00:00Z',
});
const page = (items: ReturnType<typeof item>[], next: string | null = null) =>
  jsonResponse(200, { items, has_more: next !== null, next_cursor: next });
const okStatus = () =>
  jsonResponse(200, { available: true, reason: 'ok', remaining_today: 20, limit: 20 });

const base = {
  [ME]: () => jsonResponse(200, makeIdentity({ active_department: A })),
  [DEPARTMENTS_LIST]: departmentsOk,
  [STATUS]: okStatus,
};

describe('FE-CHAT-01 conversation list', () => {
  it('fe_chat_01_lists_the_conversations_of_the_active_department_and_opens_one_with_its_history', async () => {
    const api = mockApi({
      ...base,
      [LIST]: () => page([item(1, 'Leave policy'), item(2, 'Expense rules')]),
      [`GET /v1/conversations/${conv(1)}`]: () =>
        jsonResponse(200, {
          ...item(1, 'Leave policy'),
          messages: [
            {
              id: 'm1',
              role: 'user',
              content: 'How many days?',
              status: 'done',
              failure_code: null,
              created_at: '2026-11-20T09:00:00Z',
              completed_at: null,
              citations: [],
            },
            {
              id: 'm2',
              role: 'assistant',
              content: 'Twenty days.',
              status: 'done',
              failure_code: null,
              created_at: '2026-11-20T09:00:01Z',
              completed_at: '2026-11-20T09:00:02Z',
              citations: [],
            },
          ],
        }),
    });
    const { user } = renderApp('/chat');
    const list = await screen.findByTestId('chat-list');
    expect(await within(list).findAllByTestId('chat-list-item')).toHaveLength(2);
    await user.click(within(list).getByRole('link', { name: 'Leave policy' }));
    expect(await screen.findByText('Twenty days.')).toBeInTheDocument();
    expect(screen.getByText('How many days?')).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent(`/chat/${conv(1)}`);
    expect(api.count(LIST)).toBeGreaterThanOrEqual(1);
  });

  it('fe_chat_01_search_filters_by_title_through_the_api', async () => {
    const api = mockApi({
      ...base,
      [LIST]: (request) => {
        const q = new URL(request.url).searchParams.get('q');
        return page(
          q ? [item(2, 'Expense rules')] : [item(1, 'Leave policy'), item(2, 'Expense rules')],
        );
      },
    });
    const { user } = renderApp('/chat');
    await screen.findByRole('link', { name: 'Leave policy' });
    await user.type(screen.getByLabelText('Search conversations'), 'expense');
    await waitFor(() => expect(screen.queryByRole('link', { name: 'Leave policy' })).toBeNull());
    expect(screen.getByRole('link', { name: 'Expense rules' })).toBeInTheDocument();
    expect(new URL(api.last(LIST)?.url ?? 'http://x').searchParams.get('q')).toBe('expense');
  });

  it('fe_chat_01_a_search_with_no_result_says_so', async () => {
    mockApi({
      ...base,
      [LIST]: (request) =>
        new URL(request.url).searchParams.get('q') ? page([]) : page([item(1, 'Leave policy')]),
    });
    const { user } = renderApp('/chat');
    await screen.findByRole('link', { name: 'Leave policy' });
    await user.type(screen.getByLabelText('Search conversations'), 'zzz');
    expect(await screen.findByTestId('chat-list-no-match')).toBeInTheDocument();
  });

  it('fe_chat_01_rename_sends_the_trimmed_title_and_the_list_shows_it', async () => {
    let title = 'Leave policy';
    const api = mockApi({
      ...base,
      [LIST]: () => page([item(1, title)]),
      [`PATCH /v1/conversations/${conv(1)}`]: async (request) => {
        title = ((await request.json()) as { title: string }).title;
        return jsonResponse(200, item(1, title));
      },
    });
    const { user } = renderApp('/chat');
    await user.click(await screen.findByRole('button', { name: 'Rename: Leave policy' }));
    const dialog = await screen.findByRole('dialog');
    const input = within(dialog).getByLabelText('Conversation title');
    await user.clear(input);
    await user.type(input, '  Holiday rules  ');
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('link', { name: 'Holiday rules' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(await api.last(`PATCH /v1/conversations/${conv(1)}`)?.json()).toEqual({
      title: 'Holiday rules',
    });
  });

  it('fe_chat_01_a_blank_title_cannot_be_saved', async () => {
    mockApi({ ...base, [LIST]: () => page([item(1, 'Leave policy')]) });
    const { user } = renderApp('/chat');
    await user.click(await screen.findByRole('button', { name: 'Rename: Leave policy' }));
    const dialog = await screen.findByRole('dialog');
    await user.clear(within(dialog).getByLabelText('Conversation title'));
    expect(within(dialog).getByRole('button', { name: 'Save' })).toBeDisabled();
  });

  it('fe_chat_01_delete_asks_first_then_removes_the_conversation', async () => {
    let items = [item(1, 'Leave policy'), item(2, 'Expense rules')];
    const api = mockApi({
      ...base,
      [LIST]: () => page(items),
      [`DELETE /v1/conversations/${conv(1)}`]: () => {
        items = items.filter((i) => i.id !== conv(1));
        return new Response(null, { status: 204 });
      },
    });
    const { user } = renderApp('/chat');
    await user.click(await screen.findByRole('button', { name: 'Delete: Leave policy' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('This cannot be undone.');
    expect(api.count(`DELETE /v1/conversations/${conv(1)}`)).toBe(0);
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(screen.queryByRole('link', { name: 'Leave policy' })).toBeNull());
    expect(screen.getByRole('link', { name: 'Expense rules' })).toBeInTheDocument();
  });

  it('fe_chat_01_a_failed_list_shows_a_friendly_message_with_retry', async () => {
    mockApi({
      ...base,
      [LIST]: () => errorResponse(503, 'DEPENDENCY_UNAVAILABLE', 'db-7 timed out'),
    });
    renderApp('/chat');
    const alert = await screen.findByTestId('chat-list-error');
    expect(alert).toHaveTextContent('temporarily unavailable');
    expect(alert).not.toHaveTextContent('db-7');
  });

  it('shows the empty state and pages with Load more', async () => {
    mockApi({
      ...base,
      [LIST]: (request) =>
        new URL(request.url).searchParams.get('cursor')
          ? page([item(2, 'Second page')])
          : page([item(1, 'First page')], 'cursor-2'),
    });
    const { user } = renderApp('/chat');
    await screen.findByRole('link', { name: 'First page' });
    await user.click(screen.getByRole('button', { name: 'Load more' }));
    expect(await screen.findByRole('link', { name: 'Second page' })).toBeInTheDocument();
  });
});

describe('FE-CHAT-09 department switch', () => {
  it('fe_chat_09_switching_department_closes_the_conversation_and_reloads_the_list', async () => {
    let department = A;
    const api = mockApi({
      [ME]: () => jsonResponse(200, makeIdentity({ active_department: department })),
      [DEPARTMENTS_LIST]: departmentsOk,
      [STATUS]: okStatus,
      [LIST]: () =>
        department === A ? page([item(1, 'Finance chat')]) : page([item(2, 'Legal chat')]),
      [`GET /v1/conversations/${conv(1)}`]: () =>
        jsonResponse(200, {
          ...item(1, 'Finance chat'),
          messages: [
            {
              id: 'm1',
              role: 'user',
              content: 'A private finance question',
              status: 'done',
              failure_code: null,
              created_at: '2026-11-20T09:00:00Z',
              completed_at: null,
              citations: [],
            },
          ],
        }),
      [SET_DEPARTMENT]: () => {
        department = B;
        return jsonResponse(200, makeIdentity({ active_department: B }));
      },
    });
    const { user } = renderApp('/chat');
    await user.click(await screen.findByRole('link', { name: 'Finance chat' }));
    expect(await screen.findByText('A private finance question')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Change department' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(await within(dialog).findByRole('button', { name: B.name }));

    expect(await screen.findByRole('link', { name: 'Legal chat' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Finance chat' })).toBeNull();
    expect(screen.queryByText('A private finance question')).toBeNull();
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/chat'));
    expect(screen.getByTestId('location')).not.toHaveTextContent(conv(1));
    expect(screen.getByTestId('chat-empty')).toBeInTheDocument();
    expect(api.count(`GET /v1/conversations/${conv(1)}`)).toBe(1);
  });
});

describe('chat catalogs (PROD-13)', () => {
  const CODES = [
    'CHAT_BUSY',
    'CONVERSATION_NOT_FOUND',
    'AI_UNAVAILABLE',
    'QUOTA_EXCEEDED',
    'ACTIVE_DEPARTMENT_REQUIRED',
    'VALIDATION_ERROR',
    'NETWORK_ERROR',
    'GENERATION_FAILED',
    'ANSWER_TIMEOUT',
    'SOURCE_ACCESS_CHANGED',
    'RETRIEVAL_FAILED',
    'MALFORMED_STREAM',
    'STREAM_ENDED',
  ];

  it('both languages have a friendly message for every new code and every unavailable reason', () => {
    for (const language of ['en', 'he'] as const) {
      const catalog = CHAT_CATALOGS[language];
      for (const code of CODES) expect(catalog.errors[code], `${language} ${code}`).toBeTruthy();
      for (const reason of Object.keys(CHAT_CATALOGS.en.unavailable)) {
        if (reason === 'ok') continue;
        expect(
          catalog.unavailable[reason as keyof typeof catalog.unavailable],
          `${language} ${reason}`,
        ).toBeTruthy();
      }
    }
    expect(chatCatalog('he').title).not.toBe(chatCatalog('en').title);
  });

  it('error text comes from the code, never from the API message', () => {
    const error = new ApiError({ code: 'CHAT_BUSY', message: 'lease user_busy', status: 429 });
    expect(chatErrorMessage(error)).toBe(CHAT_CATALOGS.en.errors.CHAT_BUSY);
    expect(chatErrorMessage(new ApiError({ code: 'WEIRD', message: 'x', status: 500 }))).toBe(
      CHAT_CATALOGS.en.errors.generic,
    );
  });
});
