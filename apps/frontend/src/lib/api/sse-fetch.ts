/**
 * Fetch-based SSE reader for POST streams (FE-CHAT-13, M4 plan F5). `EventSource` cannot POST, cannot
 * send the CSRF header and cannot be aborted with an `AbortController`, so chat uses this beside the
 * `EventSource` helper in `sse.ts` (which the Admin status stream keeps).
 *
 * The parser buffers partial lines across network chunks, handles several events in one chunk, ignores
 * comment lines (the `: keepalive` line) and joins multi-line `data:` fields. It knows nothing about
 * JSON: the caller validates the data of each event.
 */
export interface SseMessage {
  /** The `event:` name, `message` when the block had none. */
  event: string;
  data: string;
}

export class SseParser {
  private buffer = '';
  private eventName = '';
  private dataLines: string[] = [];

  /** Feed decoded text. Returns every event completed by it, in order. */
  push(chunk: string): SseMessage[] {
    this.buffer += chunk;
    const out: SseMessage[] = [];
    // A trailing "\r" may be the first half of "\r\n" whose "\n" arrives in the next chunk: keep it.
    const held = this.buffer.endsWith('\r');
    const text = held ? this.buffer.slice(0, -1) : this.buffer;
    const parts = text.split(/\r\n|\n|\r/);
    const rest = parts.pop() ?? '';
    this.buffer = held ? `${rest}\r` : rest;
    for (const line of parts) {
      const message = this.line(line);
      if (message) out.push(message);
    }
    return out;
  }

  /**
   * End of input. An event without its closing blank line is incomplete and is dropped, as the SSE
   * rules say: half an event never reaches the caller.
   */
  finish(): void {
    this.buffer = '';
    this.eventName = '';
    this.dataLines = [];
  }

  private line(line: string): SseMessage | null {
    if (line === '') {
      const hasData = this.dataLines.length > 0;
      const message = hasData
        ? { event: this.eventName || 'message', data: this.dataLines.join('\n') }
        : null;
      this.eventName = '';
      this.dataLines = [];
      return message;
    }
    if (line.startsWith(':')) return null; // comment, for example the keepalive
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'event') this.eventName = value;
    else if (field === 'data') this.dataLines.push(value);
    // `id` and `retry` are not used by this API.
    return null;
  }
}

/**
 * Read a response body until it ends, an abort, or `onMessage` returns `false`. Resolves `true` when the
 * body ended on its own, `false` when it stopped because of the abort or the callback.
 */
export async function readSseBody(
  body: ReadableStream<Uint8Array>,
  onMessage: (message: SseMessage) => boolean | void,
  signal?: AbortSignal,
): Promise<boolean> {
  const reader = body.getReader();
  const decoder = new TextDecoder('utf-8');
  const parser = new SseParser();
  const onAbort = () => {
    void reader.cancel().catch(() => undefined);
  };
  if (signal?.aborted) {
    onAbort();
    return false;
  }
  signal?.addEventListener('abort', onAbort, { once: true });
  try {
    for (;;) {
      let chunk: ReadableStreamReadResult<Uint8Array>;
      try {
        chunk = await reader.read();
      } catch (error) {
        if (signal?.aborted) return false;
        throw error;
      }
      if (signal?.aborted) return false;
      if (chunk.done) {
        const tail = decoder.decode();
        if (tail)
          for (const message of parser.push(tail)) if (onMessage(message) === false) return false;
        parser.finish();
        return true;
      }
      const text = decoder.decode(chunk.value, { stream: true });
      for (const message of parser.push(text)) {
        if (onMessage(message) === false) {
          onAbort();
          return false;
        }
      }
    }
  } finally {
    signal?.removeEventListener('abort', onAbort);
  }
}
