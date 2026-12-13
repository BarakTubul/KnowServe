/** Helpers for scripted `text/event-stream` responses (chat, FE-CHAT-*). */

const encoder = new TextEncoder();

/** One SSE block with a JSON data line, as `format_sse_event` writes it. */
export function sse(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

export const KEEPALIVE = ': keepalive\n\n';

function streamResponse(body: ReadableStream<Uint8Array>): Response {
  return new Response(body, {
    status: 200,
    headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-cache, no-transform' },
  });
}

/** A response that sends the given chunks (strings or bytes) one after the other, then ends. */
export function sseResponse(chunks: (string | Uint8Array)[]): Response {
  return streamResponse(
    new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) {
          controller.enqueue(typeof chunk === 'string' ? encoder.encode(chunk) : chunk);
        }
        controller.close();
      },
    }),
  );
}

/**
 * A stream the test drives by hand: `push` sends a chunk, `end` closes it, `fail` errors it. `cancelled`
 * becomes true when the reader cancels it, which is what a Stop (an abort) does.
 */
export function controlledSse() {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const state = { cancelled: false };
  const response = streamResponse(
    new ReadableStream<Uint8Array>({
      start(c) {
        controller = c;
      },
      cancel() {
        state.cancelled = true;
      },
    }),
  );
  return {
    response,
    state,
    push(chunk: string) {
      if (!state.cancelled) controller.enqueue(encoder.encode(chunk));
    },
    end() {
      if (!state.cancelled) controller.close();
    },
    fail() {
      controller.error(new Error('connection reset'));
    },
  };
}
