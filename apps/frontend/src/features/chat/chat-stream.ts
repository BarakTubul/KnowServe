import { z } from 'zod';
import { resolveBaseUrl } from '@/lib/api/client';
import { getCsrfToken } from '@/lib/api/csrf';
import { ApiError, parseApiError } from '@/lib/api/errors';
import { emitApiError } from '@/lib/api/events';
import type { components } from '@/lib/api/schema';
import { readSseBody } from '@/lib/api/sse-fetch';

export type ChatStreamRequest = components['schemas']['ChatStreamRequest'];

export interface DoneCitation {
  label: string;
  document_id: string;
  page: number;
  title: string;
}

/** The events of docs/contracts/chat-api.md, plus `malformed` for data that fails validation. */
export type ChatStreamEvent =
  | { type: 'searching'; conversationId: string; messageId: string }
  | { type: 'generating'; sources: number }
  | { type: 'delta'; text: string }
  | {
      type: 'done';
      messageId: string;
      text: string;
      citations: DoneCitation[];
      usageAvailable: boolean;
    }
  | { type: 'error'; code: string; message: string }
  | { type: 'malformed'; event: string };

const searching = z.object({ conversation_id: z.string().min(1), message_id: z.string().min(1) });
const generating = z.object({ sources: z.number().int().min(0) });
const delta = z.object({ text: z.string() });
const done = z.object({
  message_id: z.string().min(1),
  text: z.string(),
  citations: z.array(
    z.object({
      label: z.string(),
      document_id: z.string().min(1),
      page: z.number().int().min(1),
      title: z.string(),
    }),
  ),
  usage_available: z.boolean(),
});
const failure = z.object({ code: z.string().min(1), message: z.string() });

const KNOWN = new Set(['searching', 'generating', 'delta', 'done', 'error']);

/**
 * Turn one SSE message into a typed event (FE-CHAT-13). Data that is not JSON, or does not match the
 * fixed shape of its event, becomes `malformed` and never reaches the answer text. An event name the
 * contract does not define is ignored (it returns `null`).
 */
export function parseChatEvent(name: string, data: string): ChatStreamEvent | null {
  if (!KNOWN.has(name)) return null;
  const bad: ChatStreamEvent = { type: 'malformed', event: name };
  let json: unknown;
  try {
    json = JSON.parse(data);
  } catch {
    return bad;
  }
  switch (name) {
    case 'searching': {
      const p = searching.safeParse(json);
      return p.success
        ? {
            type: 'searching',
            conversationId: p.data.conversation_id,
            messageId: p.data.message_id,
          }
        : bad;
    }
    case 'generating': {
      const p = generating.safeParse(json);
      return p.success ? { type: 'generating', sources: p.data.sources } : bad;
    }
    case 'delta': {
      const p = delta.safeParse(json);
      return p.success ? { type: 'delta', text: p.data.text } : bad;
    }
    case 'done': {
      const p = done.safeParse(json);
      return p.success
        ? {
            type: 'done',
            messageId: p.data.message_id,
            text: p.data.text,
            citations: p.data.citations,
            usageAvailable: p.data.usage_available,
          }
        : bad;
    }
    default: {
      const p = failure.safeParse(json);
      return p.success ? { type: 'error', code: p.data.code, message: p.data.message } : bad;
    }
  }
}

export type StreamOutcome =
  /** A `done`, `error` or malformed event ended the stream. */
  | 'terminal'
  /** The body ended with no terminal event: the connection dropped. */
  | 'ended'
  /** The caller aborted (Stop, a department switch, leaving the page). */
  | 'aborted';

function absoluteBase(): string {
  const base = resolveBaseUrl();
  return base.startsWith('/') ? `${globalThis.location.origin}${base}` : base;
}

/**
 * `POST /v1/chat/stream` read with fetch (F5). Refusals before the stream opens (401, 403, 409, 422,
 * 429, 503) are the normal error envelope: they throw an `ApiError` and go to the global handler like
 * every other authenticated call, so a 401 follows FE-AUTH-05 (FE-CHAT-08). A network failure throws a
 * `NETWORK_ERROR`. A stop is not an error: it resolves `aborted`.
 */
export async function streamChat(
  request: ChatStreamRequest,
  onEvent: (event: ChatStreamEvent) => void,
  signal: AbortSignal,
): Promise<StreamOutcome> {
  const headers = new Headers({
    Accept: 'text/event-stream',
    'Content-Type': 'application/json',
  });
  const csrf = getCsrfToken();
  if (csrf) headers.set('X-CSRF-Token', csrf);
  let response: Response;
  try {
    response = await globalThis.fetch(
      new Request(`${absoluteBase()}/v1/chat/stream`, {
        method: 'POST',
        headers,
        body: JSON.stringify(request),
        credentials: 'include',
        signal,
      }),
    );
  } catch {
    if (signal.aborted) return 'aborted';
    throw new ApiError({ code: 'NETWORK_ERROR', message: 'Could not reach the API', status: 0 });
  }
  const type = response.headers.get('content-type') ?? '';
  if (!response.ok || !type.includes('text/event-stream') || !response.body) {
    let body: unknown;
    try {
      body = await response.json();
    } catch {
      body = undefined;
    }
    const error = parseApiError(
      response.status,
      body,
      response.headers.get('X-Request-ID'),
      response.headers.get('Retry-After'),
    );
    emitApiError(error);
    throw error;
  }
  let terminal = false;
  let finished: boolean;
  try {
    finished = await readSseBody(
      response.body,
      (message) => {
        const event = parseChatEvent(message.event, message.data);
        if (!event) return;
        onEvent(event);
        if (event.type === 'done' || event.type === 'error' || event.type === 'malformed') {
          terminal = true;
          return false; // nothing after the terminal event is read
        }
      },
      signal,
    );
  } catch {
    if (signal.aborted) return 'aborted';
    throw new ApiError({ code: 'NETWORK_ERROR', message: 'The stream was interrupted', status: 0 });
  }
  if (terminal) return 'terminal';
  if (signal.aborted) return 'aborted';
  return finished ? 'ended' : 'aborted';
}
