import { afterEach, describe, expect, it, vi } from 'vitest';
import { setCsrfToken } from '@/lib/api/csrf';
import { ApiError } from '@/lib/api/errors';
import { subscribeApiErrors } from '@/lib/api/events';
import { errorResponse, mockApi } from '@/test/fake-api';
import { controlledSse, sse, sseResponse } from '@/test/fake-sse';
import { parseChatEvent, streamChat, type ChatStreamEvent } from './chat-stream';

const STREAM = 'POST /v1/chat/stream';
const CONV = '00000000-0000-4000-8000-0000000000c1';
const MSG = '00000000-0000-4000-8000-0000000000d1';

async function run(request = { message: 'hello' }, signal = new AbortController().signal) {
  const events: ChatStreamEvent[] = [];
  const outcome = await streamChat(request, (event) => events.push(event), signal);
  return { events, outcome };
}

afterEach(() => setCsrfToken(null));

describe('FE-CHAT-13 stream events', () => {
  it('fe_chat_13_events_split_across_chunks_and_two_in_one_chunk_are_typed_in_order', async () => {
    const done = sse('done', {
      message_id: MSG,
      text: 'Hi there',
      citations: [],
      usage_available: true,
    });
    mockApi({
      [STREAM]: () =>
        sseResponse([
          sse('searching', { conversation_id: CONV, message_id: MSG }).slice(0, 25),
          sse('searching', { conversation_id: CONV, message_id: MSG }).slice(25) +
            sse('generating', { sources: 2 }) +
            ': keepalive\n\n',
          sse('delta', { text: 'Hi ' }) + sse('delta', { text: 'there' }),
          done,
        ]),
    });
    const { events, outcome } = await run();
    expect(events.map((e) => e.type)).toEqual([
      'searching',
      'generating',
      'delta',
      'delta',
      'done',
    ]);
    expect(events[0]).toEqual({ type: 'searching', conversationId: CONV, messageId: MSG });
    expect(outcome).toBe('terminal');
  });

  it('fe_chat_13_malformed_data_is_reported_as_malformed_and_nothing_after_it_is_read', async () => {
    mockApi({
      [STREAM]: () =>
        sseResponse([
          'event: delta\ndata: {not json\n\n',
          sse('delta', { text: 'must not be read' }),
        ]),
    });
    const { events, outcome } = await run();
    expect(events).toEqual([{ type: 'malformed', event: 'delta' }]);
    expect(outcome).toBe('terminal');
  });

  it('fe_chat_13_known_event_with_the_wrong_shape_is_malformed_and_unknown_events_are_ignored', () => {
    expect(parseChatEvent('delta', '{"text":5}')).toEqual({ type: 'malformed', event: 'delta' });
    expect(parseChatEvent('done', '{"message_id":"m"}')).toEqual({
      type: 'malformed',
      event: 'done',
    });
    expect(parseChatEvent('ping', '{}')).toBeNull();
  });

  it('a body that ends with no terminal event is reported as ended', async () => {
    mockApi({ [STREAM]: () => sseResponse([sse('delta', { text: 'partial' })]) });
    const { events, outcome } = await run();
    expect(events).toEqual([{ type: 'delta', text: 'partial' }]);
    expect(outcome).toBe('ended');
  });

  it('an error event ends the stream with its code', async () => {
    mockApi({
      [STREAM]: () => sseResponse([sse('error', { code: 'ANSWER_TIMEOUT', message: 'slow' })]),
    });
    const { events, outcome } = await run();
    expect(events).toEqual([{ type: 'error', code: 'ANSWER_TIMEOUT', message: 'slow' }]);
    expect(outcome).toBe('terminal');
  });
});

describe('request and refusals', () => {
  it('posts JSON with the CSRF token, the cookie mode and the SSE accept header', async () => {
    setCsrfToken('csrf-1');
    const api = mockApi({ [STREAM]: () => sseResponse([]) });
    await run({ message: 'hello' });
    const request = api.last(STREAM);
    expect(request?.headers.get('x-csrf-token')).toBe('csrf-1');
    expect(request?.headers.get('accept')).toBe('text/event-stream');
    expect(request?.headers.get('content-type')).toBe('application/json');
    expect(request?.credentials).toBe('include');
    expect(await request?.json()).toEqual({ message: 'hello' });
  });

  it('fe_chat_08_a_401_reaches_the_global_handler_and_throws', async () => {
    mockApi({ [STREAM]: () => errorResponse(401, 'UNAUTHENTICATED') });
    const seen: ApiError[] = [];
    const off = subscribeApiErrors((error) => seen.push(error));
    await expect(run()).rejects.toMatchObject({ code: 'UNAUTHENTICATED', status: 401 });
    off();
    expect(seen).toHaveLength(1);
    expect(seen[0]?.status).toBe(401);
  });

  it('a refusal before the stream keeps its code and Retry-After', async () => {
    mockApi({ [STREAM]: () => errorResponse(429, 'CHAT_BUSY', 'busy', { 'retry-after': '7' }) });
    await expect(run()).rejects.toMatchObject({
      code: 'CHAT_BUSY',
      status: 429,
      retryAfterSeconds: 7,
    });
  });

  it('a network failure becomes NETWORK_ERROR', async () => {
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('failed to fetch')));
    await expect(run()).rejects.toMatchObject({ code: 'NETWORK_ERROR' });
  });

  it('fe_chat_10_aborting_cancels_the_body_and_resolves_aborted', async () => {
    const live = controlledSse();
    mockApi({ [STREAM]: () => live.response });
    const abort = new AbortController();
    const pending = run({ message: 'hello' }, abort.signal);
    await vi.waitFor(() => expect(live.state.cancelled).toBe(false));
    live.push(sse('delta', { text: 'a' }));
    await new Promise((resolve) => setTimeout(resolve, 10));
    abort.abort();
    const { events, outcome } = await pending;
    expect(outcome).toBe('aborted');
    expect(events).toEqual([{ type: 'delta', text: 'a' }]);
    expect(live.state.cancelled).toBe(true);
  });
});
