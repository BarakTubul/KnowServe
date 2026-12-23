import { act, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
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
import { LANGUAGE_STORAGE_KEY } from '@/lib/i18n/languages';
import { MESSAGES_LEFT_SHOWN_BELOW } from './chat-allowance';
import { CHAT_CATALOGS, allowanceResetTime, failureText } from './chat-messages';

const [A] = DEPARTMENTS;
if (!A) throw new Error('fixture needs departments');

const LIST = 'GET /v1/conversations';
const STATUS = 'GET /v1/chat/status';
const STREAM = 'POST /v1/chat/stream';
const CONV = '00000000-0000-4000-8000-0000000000c1';
const MSG = '00000000-0000-4000-8000-0000000000d1';
const MSG2 = '00000000-0000-4000-8000-0000000000d2';
const DOC = '00000000-0000-4000-8000-0000000000a1';

const en = CHAT_CATALOGS.en;
const he = CHAT_CATALOGS.he;

type Status = Record<string, unknown>;

const pipeline: Status = {
  available: true,
  reason: 'ok',
  remaining_today: 19,
  limit: 20,
  mode: 'pipeline',
  allowance_percent_left: null,
  messages_left: null,
};

function conversational(percent: number | null, messagesLeft: number | null = 180): Status {
  return {
    available: true,
    reason: 'ok',
    // The pipeline counts are still sent; the conversational screen must not show them.
    remaining_today: 100,
    limit: 100,
    mode: 'conversational',
    allowance_percent_left: percent,
    messages_left: messagesLeft,
  };
}

function refused(reason: 'user_allowance' | 'message_cap'): Status {
  return {
    available: false,
    reason,
    remaining_today: 100,
    limit: 100,
    mode: 'conversational',
    allowance_percent_left: reason === 'user_allowance' ? 0 : 40,
    messages_left: reason === 'message_cap' ? 0 : 120,
  };
}

function base(status: () => Status) {
  return {
    [ME]: () => jsonResponse(200, makeIdentity({ active_department: A })),
    [DEPARTMENTS_LIST]: departmentsOk,
    [LIST]: () => jsonResponse(200, { items: [], has_more: false, next_cursor: null }),
    [STATUS]: () => jsonResponse(200, status()),
  };
}

const box = () => screen.getByRole('textbox', { name: 'Your question' });

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(() => {
  Reflect.deleteProperty(Element.prototype, 'scrollIntoView');
});

describe('FE-CHAT-14 what is left of today (M6-AC12)', () => {
  it('m6_ac12_pipeline_users_keep_the_question_count', async () => {
    mockApi(base(() => pipeline));
    renderApp('/chat');
    expect(await screen.findByTestId('chat-remaining')).toHaveTextContent(
      '19 of 20 questions left today',
    );
    expect(screen.queryByTestId('chat-allowance')).toBeNull();
    expect(screen.queryByRole('meter')).toBeNull();
  });

  it('m6_ac12_a_status_without_a_mode_is_the_pipeline', async () => {
    mockApi(base(() => ({ available: true, reason: 'ok', remaining_today: 3, limit: 20 })));
    renderApp('/chat');
    expect(await screen.findByTestId('chat-remaining')).toHaveTextContent(
      '3 of 20 questions left today',
    );
  });

  it('m6_ac12_conversational_users_see_the_allowance_as_a_percentage_meter_with_a_text_label', async () => {
    mockApi(base(() => conversational(73)));
    renderApp('/chat');
    const allowance = await screen.findByTestId('chat-allowance');
    expect(allowance).toHaveTextContent("73% of today's chat allowance left");
    const meter = within(allowance).getByRole('meter', { name: "Today's chat allowance" });
    expect(meter).toHaveAttribute('value', '73');
    expect(meter).toHaveAttribute('min', '0');
    expect(meter).toHaveAttribute('max', '100');
    expect(meter).toHaveAttribute('aria-valuetext', "73% of today's chat allowance left");
    // The question count belongs to the pipeline only, and many messages left are not worth showing.
    expect(screen.queryByTestId('chat-remaining')).toBeNull();
    expect(screen.queryByTestId('chat-messages-left')).toBeNull();
    expect(document.body).not.toHaveTextContent('questions left');
  });

  it('m6_ac12_few_messages_left_are_shown_beside_the_allowance', async () => {
    mockApi(base(() => conversational(40, MESSAGES_LEFT_SHOWN_BELOW - 1)));
    renderApp('/chat');
    expect(await screen.findByTestId('chat-messages-left')).toHaveTextContent(
      `${MESSAGES_LEFT_SHOWN_BELOW - 1} messages left today`,
    );
    expect(en.messagesLeft(1)).toBe('1 message left today');
  });

  it('m6_ac12_a_conversational_status_without_an_allowance_yet_shows_no_count', async () => {
    mockApi(base(() => conversational(null, null)));
    renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await waitFor(() => expect(box()).toBeEnabled());
    expect(screen.queryByTestId('chat-allowance')).toBeNull();
    expect(screen.queryByTestId('chat-remaining')).toBeNull();
  });

  it('m6_ac12_the_allowance_is_read_again_after_each_answer', async () => {
    let percent = 80;
    mockApi({
      ...base(() => conversational(percent)),
      [STREAM]: () => {
        percent = 64;
        return sseResponse([
          sse('searching', { conversation_id: CONV, message_id: MSG }),
          sse('generating', { sources: 0 }),
          sse('done', { message_id: MSG, text: 'Hello!', citations: [], usage_available: true }),
        ]);
      },
    });
    const { user } = renderApp('/chat');
    expect(await screen.findByTestId('chat-allowance')).toHaveTextContent('80%');
    await user.type(box(), 'Hi{Enter}');
    await screen.findByText('Hello!');
    await waitFor(() => expect(screen.getByTestId('chat-allowance')).toHaveTextContent('64%'));
  });

  it('m6_ac12_the_allowance_is_in_hebrew_right_to_left_when_hebrew_is_chosen', async () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, 'he');
    mockApi(base(() => conversational(55, 3)));
    renderApp('/chat');
    const allowance = await screen.findByTestId('chat-allowance');
    expect(document.documentElement).toHaveAttribute('dir', 'rtl');
    expect(allowance).toHaveTextContent(he.allowanceLeft(55));
    expect(within(allowance).getByRole('meter', { name: he.allowanceLabel })).toBeInTheDocument();
    expect(screen.getByTestId('chat-messages-left')).toHaveTextContent(he.messagesLeft(3));
  });

  it.each(['user_allowance', 'message_cap'] as const)(
    'm6_ac12_a_%s_refusal_disables_the_box_with_its_message_and_when_chat_is_back',
    async (reason) => {
      mockApi(base(() => refused(reason)));
      renderApp('/chat');
      const alert = await screen.findByTestId('chat-unavailable');
      expect(alert).toHaveTextContent(en.unavailable[reason]);
      expect(within(alert).getByTestId('chat-available-again')).toHaveTextContent(
        en.availableAgainAt(allowanceResetTime('en')),
      );
      expect(box()).toBeDisabled();
      expect(screen.queryByTestId('chat-allowance')).toBeNull();
    },
  );

  it('m6_ac12_other_refusals_have_no_reset_time', async () => {
    mockApi(base(() => ({ ...pipeline, available: false, reason: 'ai_disabled' })));
    renderApp('/chat');
    await screen.findByTestId('chat-unavailable');
    expect(screen.queryByTestId('chat-available-again')).toBeNull();
  });

  it('m6_ac11_a_quota_refusal_of_the_stream_shows_the_retry_time', async () => {
    mockApi({
      ...base(() => conversational(1)),
      [STREAM]: () =>
        errorResponse(429, 'QUOTA_EXCEEDED', 'raw api text', { 'Retry-After': '7200' }),
    });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-allowance');
    await user.type(box(), 'Question{Enter}');
    const failed = await screen.findByTestId('chat-message-failed');
    expect(failed).toHaveTextContent(
      'The daily chat limit has been reached. Try again in 2 hours.',
    );
    expect(failed).not.toHaveTextContent('raw api text');
  });

  it('m6_ac11_a_quota_refusal_without_a_retry_time_says_tomorrow', async () => {
    mockApi({
      ...base(() => conversational(1)),
      [STREAM]: () => errorResponse(429, 'QUOTA_EXCEEDED', 'raw api text'),
    });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-allowance');
    await user.type(box(), 'Question{Enter}');
    expect(await screen.findByTestId('chat-message-failed')).toHaveTextContent(
      'The daily chat limit has been reached. Please try again tomorrow.',
    );
  });
});

describe('FE-CHAT-03 answers with 0 sources (M6 contract point 6)', () => {
  it('m6_fe_chat_03_generating_with_0_sources_renders_cleanly_and_searching_shows_once', async () => {
    const live = controlledSse();
    mockApi({ ...base(() => conversational(90)), [STREAM]: () => live.response });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'Thanks, that helps!{Enter}');
    expect(await screen.findByTestId('chat-phase')).toHaveTextContent('Searching the documents');
    await act(async () => live.push(sse('searching', { conversation_id: CONV, message_id: MSG })));
    expect(screen.getAllByTestId('chat-phase')).toHaveLength(1);
    await act(async () => live.push(sse('generating', { sources: 0 })));
    expect(await screen.findByTestId('chat-phase')).toHaveTextContent('Writing the answer');
    await act(async () => live.push(sse('delta', { text: 'You are welcome.' })));
    await act(async () =>
      live.push(
        sse('done', {
          message_id: MSG,
          text: 'You are welcome.',
          citations: [],
          usage_available: true,
        }),
      ),
    );
    live.end();
    const answer = await screen.findByTestId('chat-message-assistant');
    await waitFor(() => expect(answer).toHaveAttribute('data-status', 'done'));
    expect(answer).toHaveTextContent('You are welcome.');
    // No empty sources panel, no "0 sources", no failure.
    expect(screen.queryByTestId('chat-citations')).toBeNull();
    expect(document.body).not.toHaveTextContent(/\b0 sources?\b/i);
    expect(screen.queryByTestId('chat-message-failed')).toBeNull();
    expect(screen.queryByTestId('chat-phase')).toBeNull();
    expect(box()).toBeEnabled();
  });

  it('m6_fe_chat_03_a_follow_up_without_sources_then_one_with_sources', async () => {
    let turn = 0;
    const api = mockApi({
      ...base(() => conversational(90)),
      [STREAM]: () => {
        turn += 1;
        if (turn === 1) {
          return sseResponse([
            sse('searching', { conversation_id: CONV, message_id: MSG }),
            sse('generating', { sources: 2 }),
            sse('done', {
              message_id: MSG,
              text: 'You get 20 days [S1].',
              citations: [{ label: 'S1', document_id: DOC, page: 3, title: 'Leave policy' }],
              usage_available: true,
            }),
          ]);
        }
        return sseResponse([
          sse('searching', { conversation_id: CONV, message_id: MSG2 }),
          sse('generating', { sources: 0 }),
          sse('done', {
            message_id: MSG2,
            text: 'In short: 20 days a year.',
            citations: [],
            usage_available: true,
          }),
        ]);
      },
    });
    const { user } = renderApp('/chat');
    await screen.findByTestId('chat-composer');
    await user.type(box(), 'How many leave days?{Enter}');
    await screen.findByTestId('chat-citation');
    await waitFor(() => expect(box()).toBeEnabled());
    await user.type(box(), 'Say it shorter{Enter}');
    await screen.findByText('In short: 20 days a year.');
    expect(await api.last(STREAM)?.json()).toEqual({
      conversation_id: CONV,
      message: 'Say it shorter',
    });
    const answers = screen.getAllByTestId('chat-message-assistant');
    expect(answers).toHaveLength(2);
    expect(within(answers[0] as HTMLElement).getByTestId('chat-citations')).toBeInTheDocument();
    expect(within(answers[1] as HTMLElement).queryByTestId('chat-citations')).toBeNull();
  });
});

describe('Allowance helpers', () => {
  it('m6_ac12_the_reset_is_the_next_utc_midnight_in_local_time', () => {
    const now = new Date('2026-12-17T23:59:00Z');
    const expected = new Intl.DateTimeFormat('en-GB', {
      weekday: 'long',
      hour: '2-digit',
      minute: '2-digit',
    }).format(new Date('2026-12-18T00:00:00Z'));
    expect(allowanceResetTime('en', now)).toBe(expected);
  });

  it('m6_ac11_retry_times_in_english_and_hebrew', () => {
    expect(en.retryIn(30)).toBe('Try again in 30 seconds.');
    expect(en.retryIn(60)).toBe('Try again in 1 minute.');
    expect(en.retryIn(600)).toBe('Try again in 10 minutes.');
    expect(en.retryIn(3600)).toBe('Try again in 1 hour.');
    expect(he.retryIn(7200)).toBe('אפשר לנסות שוב בעוד 2 שעות.');
    expect(failureText('CHAT_BUSY', 7, en)).toContain('Try again in 7 seconds.');
    expect(failureText('GENERATION_FAILED', null, en)).toBe(en.errors['GENERATION_FAILED']);
  });
});
