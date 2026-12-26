import { act, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { emitApiError } from '@/lib/api/events';
import { ApiError } from '@/lib/api/errors';
import {
  DEPARTMENTS,
  DEPARTMENTS_LIST,
  ME,
  departmentsOk,
  errorResponse,
  jsonResponse,
  makeIdentity,
  mockApi,
} from '@/test/fake-api';
import { controlledSse, sse, sseResponse } from '@/test/fake-sse';
import { renderApp } from '@/test/render';
import { CHAT_CATALOGS } from './chat-messages';
import { LANGUAGE_STORAGE_KEY } from '@/lib/i18n/languages';

const [A] = DEPARTMENTS;
if (!A) throw new Error('fixture needs departments');

const LIST = 'GET /v1/conversations';
const STATUS = 'GET /v1/chat/status';
const STREAM = 'POST /v1/chat/stream';
const CONV = '00000000-0000-4000-8000-0000000000c1';
const MSG = '00000000-0000-4000-8000-0000000000d1';
const DOC1 = '00000000-0000-4000-8000-0000000000a1';
const DOC2 = '00000000-0000-4000-8000-0000000000a2';

const emptyList = () => jsonResponse(200, { items: [], has_more: false, next_cursor: null });
const okStatus = () =>
  jsonResponse(200, { available: true, reason: 'ok', remaining_today: 19, limit: 20 });

const base = {
  [ME]: () => jsonResponse(200, makeIdentity({ active_department: A })),
  [DEPARTMENTS_LIST]: departmentsOk,
  [LIST]: emptyList,
  [STATUS]: okStatus,
};

const box = () => screen.getByRole('textbox', { name: 'Your question' });
const searching = sse('searching', { conversation_id: CONV, message_id: MSG });
const generating = sse('generating', { sources: 2 });

function done(text: string, citations: unknown[] = []) {
  return sse('done', { message_id: MSG, text, citations, usage_available: true });
}

function historyMessage(overrides: Record<string, unknown>) {
  return {
    id: 'm',
    role: 'assistant',
    content: '',
    status: 'done',
    failure_code: null,
    created_at: '2026-11-20T09:00:00Z',
    completed_at: '2026-11-20T09:00:01Z',
    citations: [],
    ...overrides,
  };
}

function history(messages: unknown[]) {
  return {
    [`GET /v1/conversations/${CONV}`]: () =>
      jsonResponse(200, {
        id: CONV,
        title: 'Leave',
        created_at: '2026-11-20T09:00:00Z',
        updated_at: '2026-11-20T09:00:00Z',
        messages,
      }),
  };
}

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(() => {
  Reflect.deleteProperty(Element.prototype, 'scrollIntoView');
});

describe('FE-CHAT-02 composer', () => {
  it('fe_chat_02_enter_sends_and_shift_enter_adds_a_newline', async () => {
    const api = mockApi({ ...base, [STREAM]: () => sseResponse([searching, done('Ok')]) });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'line one{Shift>}{Enter}{/Shift}line two');
    expect(box()).toHaveValue('line one\nline two');
    expect(api.count(STREAM)).toBe(0);
    await user.keyboard('{Enter}');
    await screen.findByText('Ok');
    expect(await api.last(STREAM)?.json()).toEqual({ message: 'line one\nline two' });
    expect(box()).toHaveValue('');
  });

  it('fe_chat_02_blank_or_whitespace_input_cannot_be_sent', async () => {
    const api = mockApi({ ...base, [STREAM]: () => sseResponse([]) });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
    await user.type(box(), '   {Enter}');
    expect(api.count(STREAM)).toBe(0);
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
  });

  it('fe_chat_02_the_input_is_disabled_while_streaming_and_only_stop_works', async () => {
    const live = controlledSse();
    mockApi({ ...base, [STREAM]: () => live.response });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'Question{Enter}');
    await screen.findByTestId('chat-phase');
    expect(box()).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
    expect(screen.queryByRole('button', { name: 'Send' })).toBeNull();
  });
});

describe('FE-CHAT-03 streaming render and FE-CHAT-11 citations', () => {
  it('fe_chat_03_phases_then_tokens_then_the_validated_text_with_citation_links', async () => {
    const live = controlledSse();
    const api = mockApi({ ...base, [STREAM]: () => live.response });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'How many leave days?{Enter}');
    expect(screen.getByText('How many leave days?')).toBeInTheDocument();
    expect(await screen.findByTestId('chat-phase')).toHaveTextContent('Searching the documents');

    await act(async () => live.push(searching));
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(`/chat/${CONV}`));
    await act(async () => live.push(generating));
    expect(await screen.findByTestId('chat-phase')).toHaveTextContent('Writing the answer');

    await act(async () => live.push(sse('delta', { text: 'You get ' })));
    await act(async () => live.push(sse('delta', { text: '20 days [S1]' })));
    await act(async () => live.push(sse('delta', { text: ' and 5 more [S2].' })));
    // Labels are not shown before the server has validated them.
    expect(await screen.findByTestId('chat-answer')).toHaveTextContent(
      'You get 20 days and 5 more.',
    );
    expect(screen.getByTestId('chat-answer')).not.toHaveTextContent('[S1]');
    expect(screen.queryByTestId('chat-citations')).toBeNull();

    await act(async () =>
      live.push(
        done('You get 20 days [S1] and 5 more [S2].', [
          { label: 'S1', document_id: DOC1, page: 3, title: 'Leave policy' },
          { label: 'S2', document_id: DOC2, page: 1, title: 'Handbook' },
        ]),
      ),
    );
    await waitFor(() => expect(screen.queryByTestId('chat-phase')).toBeNull());
    expect(screen.getByTestId('chat-answer')).toHaveTextContent(
      'You get 20 days [S1] and 5 more [S2].',
    );
    const links = screen.getAllByTestId('chat-citation');
    expect(links).toHaveLength(2);
    expect(links[0]).toHaveAttribute('href', `/documents/${DOC1}?page=3`);
    expect(links[0]).toHaveTextContent('Leave policy, page 3');
    expect(links[1]).toHaveAttribute('href', `/documents/${DOC2}?page=1`);
    // A new conversation did not re-read its history while it streamed.
    expect(api.count(`GET /v1/conversations/${CONV}`)).toBe(0);
    expect(box()).toBeEnabled();
    // The scroll follows the newest message (FE-CHAT-07).
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();

    await user.click(links[0] as HTMLElement);
    expect(screen.getByTestId('location')).toHaveTextContent(`/documents/${DOC1}`);
  });

  it('fe_chat_11_history_shows_a_revoked_citation_as_unavailable_without_a_link', async () => {
    mockApi({
      ...base,
      ...history([
        historyMessage({ id: 'u', role: 'user', content: 'Question' }),
        historyMessage({
          id: 'a',
          content: 'The saved answer text stays [S1] [S2].',
          citations: [
            { label: 'S1', available: true, document_id: DOC1, page: 4, title: 'Leave policy' },
            { label: 'S2', available: false, document_id: null, page: null, title: null },
          ],
        }),
      ]),
    });
    renderApp(`/chat/${CONV}`);
    expect(await screen.findByText(/The saved answer text stays/)).toBeInTheDocument();
    const links = screen.getAllByTestId('chat-citation');
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute('href', `/documents/${DOC1}?page=4`);
    const gone = screen.getByTestId('chat-citation-unavailable');
    expect(gone).toHaveTextContent('Source no longer available');
    expect(within(gone).queryByRole('link')).toBeNull();
    expect(gone).not.toHaveTextContent('Leave policy');
  });

  it('fe_chat_11_a_citation_without_a_page_is_never_linked_even_if_marked_available', async () => {
    mockApi({
      ...base,
      ...history([
        historyMessage({
          content: 'Answer',
          citations: [{ label: 'S1', available: true, document_id: DOC1, page: null, title: 'X' }],
        }),
      ]),
    });
    renderApp(`/chat/${CONV}`);
    await screen.findByText('Answer');
    expect(screen.queryByTestId('chat-citation')).toBeNull();
    expect(screen.getByTestId('chat-citation-unavailable')).toBeInTheDocument();
  });
});

describe('FE-CHAT-11 and M5-AC13 a citation to an earlier version', () => {
  const earlier = {
    label: 'S2',
    available: true,
    earlier_version: true,
    document_id: DOC2,
    page: null,
    title: 'Travel policy',
  };

  it('m5_ac13_an_earlier_version_citation_links_to_the_document_without_a_page_or_quote', async () => {
    mockApi({
      ...base,
      ...history([
        historyMessage({
          content: 'The saved answer text stays [S1] [S2].',
          citations: [
            { label: 'S1', available: true, document_id: DOC1, page: 4, title: 'Leave policy' },
            earlier,
          ],
        }),
      ]),
    });
    const { user } = renderApp(`/chat/${CONV}`);
    expect(
      await screen.findByText(/The saved answer text stays \[S1\] \[S2\]\./),
    ).toBeInTheDocument();
    const current = screen.getByTestId('chat-citation');
    expect(current).toHaveAttribute('href', `/documents/${DOC1}?page=4`);
    const old = screen.getByTestId('chat-citation-earlier');
    expect(old).toHaveTextContent('S2: Travel policy (from an earlier version)');
    expect(old).toHaveAttribute('href', `/documents/${DOC2}`);
    expect(old).not.toHaveTextContent(/page/i);
    expect(screen.queryByTestId('chat-citation-unavailable')).toBeNull();
    await user.click(old);
    expect(screen.getByTestId('location')).toHaveTextContent(`/documents/${DOC2}`);
  });

  it('m5_ac13_an_earlier_version_citation_even_with_a_page_never_gets_a_page_target', async () => {
    mockApi({
      ...base,
      ...history([historyMessage({ content: 'Answer', citations: [{ ...earlier, page: 7 }] })]),
    });
    renderApp(`/chat/${CONV}`);
    await screen.findByText('Answer');
    expect(screen.getByTestId('chat-citation-earlier')).toHaveAttribute(
      'href',
      `/documents/${DOC2}`,
    );
  });

  it('m5_ac13_the_earlier_version_label_is_in_hebrew', async () => {
    localStorage.setItem('knowserve.locale', 'he');
    mockApi({
      ...base,
      ...history([historyMessage({ content: 'Answer', citations: [earlier] })]),
    });
    renderApp(`/chat/${CONV}`);
    await screen.findByText('Answer');
    expect(screen.getByTestId('chat-citation-earlier')).toHaveTextContent(
      'S2: Travel policy (מגרסה קודמת)',
    );
  });

  it('m5_ac13_a_deleted_document_stays_unavailable_even_if_marked_earlier_version', async () => {
    mockApi({
      ...base,
      ...history([
        historyMessage({
          content: 'Answer',
          citations: [
            { ...earlier, available: false, document_id: null, title: null, earlier_version: true },
          ],
        }),
      ]),
    });
    renderApp(`/chat/${CONV}`);
    await screen.findByText('Answer');
    expect(screen.queryByTestId('chat-citation-earlier')).toBeNull();
    expect(screen.getByTestId('chat-citation-unavailable')).toHaveTextContent(
      'Source no longer available',
    );
  });
});

describe('FE-CHAT-05 markdown without raw HTML', () => {
  it('fe_chat_05_bold_renders_and_a_script_neither_renders_nor_runs', async () => {
    (window as unknown as Record<string, unknown>)['__pwned'] = undefined;
    mockApi({
      ...base,
      ...history([
        historyMessage({
          id: 'u',
          role: 'user',
          content: '**not bold** <b>plain</b>\n  keeps   spacing',
        }),
        historyMessage({
          id: 'a',
          content:
            'This is **bold** text <script>window.__pwned = 1</script> and ![x](http://evil.test/p.png) [ok](https://example.com) [bad](javascript:alert(1))',
        }),
      ]),
    });
    const { container } = renderApp(`/chat/${CONV}`);
    const answer = await screen.findByTestId('chat-answer');
    expect(answer.querySelector('strong')).toHaveTextContent('bold');
    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    expect((window as unknown as Record<string, unknown>)['__pwned']).toBeUndefined();
    const ok = within(answer).getByRole('link', { name: 'ok' });
    expect(ok).toHaveAttribute('rel', expect.stringContaining('noopener'));
    expect(answer.innerHTML).not.toContain('javascript:');
    // User text is plain: no markdown, no HTML, whitespace kept.
    const mine = screen.getByTestId('chat-message-user');
    expect(mine.querySelector('strong')).toBeNull();
    expect(mine.querySelector('b')).toBeNull();
    expect(mine).toHaveTextContent('**not bold** <b>plain</b>');
  });
});

describe('FE-CHAT-06 failures and FE-CHAT-10 Stop', () => {
  it.each(['en', 'he'] as const)(
    'open41 a cut answer keeps the partial text and says it is incomplete (%s)',
    async (language) => {
      localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
      const live = controlledSse();
      mockApi({ ...base, [STREAM]: () => live.response });
      const { user } = renderApp('/chat');
      await screen.findByTestId('chat-composer');
      await user.type(screen.getByRole('textbox'), 'Question{Enter}');
      await act(async () =>
        live.push(searching + generating + sse('delta', { text: 'Partial answer' })),
      );
      await act(async () =>
        live.push(sse('error', { code: 'ANSWER_TRUNCATED', message: 'server text, never shown' })),
      );
      const failed = await screen.findByTestId('chat-message-failed');
      expect(failed).toHaveTextContent(CHAT_CATALOGS[language].errors.ANSWER_TRUNCATED ?? '?');
      expect(failed).not.toHaveTextContent('server text');
      expect(screen.getByTestId('chat-answer')).toHaveTextContent('Partial answer');
      localStorage.removeItem(LANGUAGE_STORAGE_KEY);
    },
  );
  it('fe_chat_06_an_error_event_marks_the_message_failed_keeps_the_partial_and_frees_the_input', async () => {
    const live = controlledSse();
    mockApi({ ...base, [STREAM]: () => live.response });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'Question{Enter}');
    await act(async () =>
      live.push(searching + generating + sse('delta', { text: 'Partial answer' })),
    );
    await act(async () =>
      live.push(sse('error', { code: 'ANSWER_TIMEOUT', message: 'provider text, never shown' })),
    );
    const failed = await screen.findByTestId('chat-message-failed');
    expect(failed).toHaveTextContent('The answer took too long');
    expect(failed).not.toHaveTextContent('provider text');
    expect(screen.getByTestId('chat-answer')).toHaveTextContent('Partial answer');
    expect(box()).toBeEnabled();
    expect(screen.queryByTestId('chat-phase')).toBeNull();
  });

  it('fe_chat_06_a_network_failure_marks_the_message_failed_and_re_enables_the_input', async () => {
    vi.stubGlobal('fetch', async (request: Request) => {
      const path = new URL(request.url).pathname.replace(/^\/api/, '');
      if (request.method === 'POST' && path === '/v1/chat/stream') throw new TypeError('offline');
      if (path === '/v1/auth/me') return jsonResponse(200, makeIdentity({ active_department: A }));
      if (path === '/v1/departments') return jsonResponse(200, { departments: DEPARTMENTS });
      if (path === '/v1/chat/status') return okStatus();
      return emptyList();
    });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'Question{Enter}');
    expect(await screen.findByTestId('chat-message-failed')).toHaveTextContent(
      'could not reach the server',
    );
    expect(box()).toBeEnabled();
  });

  it('fe_chat_06_a_connection_that_ends_without_a_terminal_event_is_a_failure', async () => {
    mockApi({
      ...base,
      [STREAM]: () => sseResponse([searching, generating, sse('delta', { text: 'cut off' })]),
    });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'Question{Enter}');
    expect(await screen.findByTestId('chat-message-failed')).toHaveTextContent(
      'connection was lost',
    );
    expect(screen.getByTestId('chat-answer')).toHaveTextContent('cut off');
  });

  it('fe_chat_13_malformed_data_is_an_error_and_is_never_shown_as_answer_text', async () => {
    mockApi({
      ...base,
      [STREAM]: () =>
        sseResponse([searching, generating, 'event: delta\ndata: {"text": oops RAW-GARBAGE\n\n']),
    });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'Question{Enter}');
    expect(await screen.findByTestId('chat-message-failed')).toHaveTextContent('could not read');
    expect(document.body).not.toHaveTextContent('RAW-GARBAGE');
  });

  it.each([
    [429, 'CHAT_BUSY', 'Another answer is still being written'],
    [404, 'CONVERSATION_NOT_FOUND', 'This conversation was not found'],
    [503, 'AI_UNAVAILABLE', 'AI chat is not available right now'],
    [429, 'QUOTA_EXCEEDED', 'daily chat limit'],
  ])('fe_chat_06_a_%i_%s_refusal_shows_its_catalog_text', async (status, code, text) => {
    mockApi({ ...base, [STREAM]: () => errorResponse(status, code, 'raw api text') });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'Question{Enter}');
    const failed = await screen.findByTestId('chat-message-failed');
    expect(failed).toHaveTextContent(text);
    expect(failed).not.toHaveTextContent('raw api text');
    expect(box()).toBeEnabled();
  });

  it('fe_chat_10_stop_aborts_the_request_and_keeps_the_partial_text_marked_stopped', async () => {
    const live = controlledSse();
    const STOP = `POST /v1/conversations/${CONV}/stop`;
    const api = mockApi({
      ...base,
      [STREAM]: () => live.response,
      [STOP]: () => new Response(null, { status: 204 }),
    });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'Question{Enter}');
    await act(async () =>
      live.push(searching + generating + sse('delta', { text: 'Half an ans' })),
    );
    await screen.findByText(/Half an ans/);
    await user.click(screen.getByRole('button', { name: 'Stop' }));
    await waitFor(() => expect(live.state.cancelled).toBe(true));
    // CHAT-12: the server is told too, because in production the closed request never reaches it.
    await waitFor(() => expect(api.count(STOP)).toBe(1));
    expect(api.last(STOP)?.headers.get('X-CSRF-Token')).toBeTruthy();
    expect(screen.getByTestId('chat-answer')).toHaveTextContent('Half an ans');
    expect(screen.getByTestId('chat-stopped')).toHaveTextContent('Stopped');
    expect(screen.queryByTestId('chat-message-failed')).toBeNull();
    expect(screen.queryByTestId('chat-phase')).toBeNull();
    expect(box()).toBeEnabled();
  });
});

describe('FE-CHAT-12 unavailable state', () => {
  it.each([
    ['ai_disabled', 'switched off'],
    ['admin_only', 'not open to your account'],
    ['user_quota', 'used all your questions'],
    ['budget', 'daily budget'],
    ['emergency_override', 'paused for maintenance'],
    ['global_quota', 'reached its limit for today'],
  ])('fe_chat_12_%s_disables_the_input_with_an_explanation', async (reason, text) => {
    mockApi({
      ...base,
      [STATUS]: () =>
        jsonResponse(200, { available: false, reason, remaining_today: 0, limit: 20 }),
      [LIST]: () =>
        jsonResponse(200, {
          items: [
            {
              id: CONV,
              title: 'Earlier chat',
              created_at: '2026-11-20T09:00:00Z',
              updated_at: '2026-11-20T09:00:00Z',
            },
          ],
          has_more: false,
          next_cursor: null,
        }),
    });
    renderApp('/chat');
    const note = await screen.findByTestId('chat-unavailable');
    expect(note).toHaveTextContent(text);
    expect(box()).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
    // History stays usable.
    expect(await screen.findByRole('link', { name: 'Earlier chat' })).toBeInTheDocument();
  });

  it('fe_chat_12_a_refused_stream_re_reads_the_status_and_shows_the_disabled_state', async () => {
    let available = true;
    mockApi({
      ...base,
      [STATUS]: () =>
        available
          ? okStatus()
          : jsonResponse(200, {
              available: false,
              reason: 'ai_disabled',
              remaining_today: 0,
              limit: 20,
            }),
      [STREAM]: () => {
        available = false;
        return errorResponse(503, 'AI_UNAVAILABLE');
      },
    });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'Question{Enter}');
    expect(await screen.findByTestId('chat-unavailable')).toHaveTextContent('switched off');
    expect(box()).toBeDisabled();
  });

  it('fe_chat_12_an_unreadable_status_does_not_lock_the_box', async () => {
    mockApi({ ...base, [STATUS]: () => errorResponse(503, 'DEPENDENCY_UNAVAILABLE') });
    renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await waitFor(() => expect(box()).toBeEnabled());
    expect(screen.queryByTestId('chat-unavailable')).toBeNull();
  });
});

describe('history and stream lifetime', () => {
  it('a conversation that is not found shows a friendly message and a way to start a new one', async () => {
    mockApi({
      ...base,
      [`GET /v1/conversations/${CONV}`]: () =>
        errorResponse(404, 'CONVERSATION_NOT_FOUND', 'owned by someone else'),
    });
    renderApp(`/chat/${CONV}`);
    const alert = await screen.findByTestId('chat-history-error');
    expect(alert).toHaveTextContent('This conversation was not found');
    expect(alert).not.toHaveTextContent('someone else');
    expect(within(alert).getByRole('link', { name: 'New chat' })).toHaveAttribute('href', '/chat');
  });

  it('a failed or stopped answer from history is labeled', async () => {
    mockApi({
      ...base,
      ...history([
        historyMessage({ id: 'a', content: 'Cut short', status: 'aborted' }),
        historyMessage({
          id: 'b',
          content: '',
          status: 'failed',
          failure_code: 'GENERATION_FAILED',
        }),
      ]),
    });
    renderApp(`/chat/${CONV}`);
    expect(await screen.findByTestId('chat-stopped')).toBeInTheDocument();
    expect(screen.getByTestId('chat-message-failed')).toHaveTextContent('could not be completed');
  });

  it('fe_chat_09_ending_the_session_mid_stream_aborts_it', async () => {
    const live = controlledSse();
    mockApi({ ...base, [STREAM]: () => live.response });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'Question{Enter}');
    await act(async () => live.push(searching + generating));
    await screen.findByText('Writing the answer...');
    // The API ends the session (FE-AUTH-05): the guards leave the protected routes.
    act(() => emitApiError(new ApiError({ code: 'SESSION_EXPIRED', message: 'x', status: 401 })));
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/login'));
    expect(live.state.cancelled).toBe(true);
    expect(screen.queryByTestId('chat-page')).toBeNull();
  });

  it('fe_chat_08_a_401_when_asking_follows_the_session_flow', async () => {
    mockApi({ ...base, [STREAM]: () => errorResponse(401, 'UNAUTHENTICATED') });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'Question{Enter}');
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/login'));
  });

  it('opening another conversation while one streams aborts the stream', async () => {
    const live = controlledSse();
    mockApi({
      ...base,
      [STREAM]: () => live.response,
      [LIST]: () =>
        jsonResponse(200, {
          items: [
            {
              id: CONV,
              title: 'Other chat',
              created_at: '2026-11-20T09:00:00Z',
              updated_at: '2026-11-20T09:00:00Z',
            },
          ],
          has_more: false,
          next_cursor: null,
        }),
      ...history([historyMessage({ content: 'Old answer' })]),
    });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'Question{Enter}');
    await screen.findByTestId('chat-phase');
    await user.click(await screen.findByRole('link', { name: 'Other chat' }));
    expect(await screen.findByText('Old answer')).toBeInTheDocument();
    expect(live.state.cancelled).toBe(true);
    expect(screen.queryByTestId('chat-phase')).toBeNull();
  });
});
