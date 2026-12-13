// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { handle, type Env } from '../../../functions/api/[[path]]';
import { setCsrfToken } from '@/lib/api/csrf';
import { streamChat, type ChatStreamEvent } from './chat-stream';

// M4-AC24: the chat client's request through the Pages Function proxy (functions/api/[[path]].ts).
const SECRET = 'local-only-proxy-secret-not-a-secret';
const ENV: Env = { API_ORIGIN: 'https://api.example.run.app', PROXY_SHARED_SECRET: SECRET };

describe('m4 chat stream through the proxy', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    setCsrfToken(null);
  });

  it('m4_ac24_chat_request_with_browser_headers_reaches_upstream_and_streams_back', async () => {
    // The request is built by the real chat client (streamChat), so a header it adds that the proxy
    // does not forward fails here. The stubbed fetch plays the browser: it adds what a browser adds
    // to a credentialed same-origin POST, then hands the request to the Pages Function.
    // A local check only: M4-AC20 still checks the deployed edge (docs/contracts/proxy.md).
    vi.stubGlobal('location', { origin: 'https://app.pages.dev' });
    setCsrfToken('csrf-test-token');
    const enc = new TextEncoder();
    let upstreamClosed = false;
    let closeUpstream: () => void = () => {};
    let seen: Request | undefined;
    const upstream = vi.fn(async (r: Request) => {
      seen = r;
      expect(JSON.parse(await r.text())).toEqual({ message: 'What is the travel policy?' });
      const body = new ReadableStream<Uint8Array>({
        start(c) {
          c.enqueue(
            enc.encode('event: searching\ndata: {"conversation_id":"c1","message_id":"m1"}\n\n'),
          );
          c.enqueue(enc.encode('event: delta\ndata: {"text":"Hi"}\n\n'));
          closeUpstream = () => {
            upstreamClosed = true;
            c.enqueue(
              enc.encode(
                'event: done\ndata: {"message_id":"m1","text":"Hi","citations":[],' +
                  '"usage_available":true}\n\n',
              ),
            );
            c.close();
          };
        },
      });
      return new Response(body, {
        headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-cache' },
      });
    });
    let clientRequest: Request | undefined;
    vi.stubGlobal('fetch', async (client: Request) => {
      clientRequest = client;
      const headers = new Headers(client.headers);
      headers.set('cookie', 'ks_session=abc; ks_csrf=def');
      headers.set('origin', 'https://app.pages.dev');
      headers.set('referer', 'https://app.pages.dev/chat');
      headers.set(
        'user-agent',
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) ' +
          'Chrome/131.0.0.0 Safari/537.36',
      );
      headers.set('accept-language', 'en-US,en;q=0.9,he;q=0.8');
      headers.set('accept-encoding', 'gzip, deflate, br, zstd');
      headers.set('sec-fetch-site', 'same-origin');
      headers.set('sec-fetch-mode', 'cors');
      headers.set('sec-fetch-dest', 'empty');
      headers.set('sec-ch-ua-platform', '"Windows"');
      headers.set('cf-connecting-ip', '203.0.113.9');
      const browser = new Request(client.url, {
        method: client.method,
        headers,
        body: await client.text(),
        signal: client.signal,
      });
      return handle(browser, ENV, upstream);
    });

    const events: ChatStreamEvent[] = [];
    const outcome = streamChat(
      { message: 'What is the travel policy?' },
      (e: ChatStreamEvent) => {
        events.push(e);
        if (e.type === 'delta') {
          // The first delta reached the client while the upstream stream is still open.
          expect(upstreamClosed).toBe(false);
          closeUpstream();
        }
      },
      new AbortController().signal,
    );
    expect(await outcome).toBe('terminal');
    expect(events.map((e) => e.type)).toEqual(['searching', 'delta', 'done']);

    expect(clientRequest?.url).toBe('https://app.pages.dev/api/v1/chat/stream');
    expect(seen?.url).toBe('https://api.example.run.app/v1/chat/stream');
    expect(seen?.method).toBe('POST');
    const h = seen!.headers;
    // Every header the chat client sets reaches the API unchanged.
    for (const [name, value] of clientRequest!.headers) expect(h.get(name)).toBe(value);
    expect(h.get('accept')).toBe('text/event-stream');
    expect(h.get('content-type')).toBe('application/json');
    expect(h.get('x-csrf-token')).toBe('csrf-test-token');
    // The browser headers the API reads (session, CSRF origin check, rate-limit identity) arrive.
    expect(h.get('cookie')).toBe('ks_session=abc; ks_csrf=def');
    expect(h.get('origin')).toBe('https://app.pages.dev');
    expect(h.get('user-agent')).toContain('Chrome/131');
    expect(h.get('x-ks-client-ip')).toBe('203.0.113.9');
    expect(h.get('x-ks-proxy-secret')).toBe(SECRET);
    expect(h.get('x-request-id')).toMatch(/^req_[0-9a-f]{16}$/);
    // Headers outside the allow-list stay at the edge.
    for (const name of ['referer', 'accept-encoding', 'sec-fetch-site', 'sec-ch-ua-platform']) {
      expect(h.has(name)).toBe(false);
    }
  });
});
