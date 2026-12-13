import { describe, expect, it } from 'vitest';
import { sseResponse } from '@/test/fake-sse';
import { SseParser, readSseBody, type SseMessage } from './sse-fetch';

function parseAll(chunks: string[]): SseMessage[] {
  const parser = new SseParser();
  return chunks.flatMap((chunk) => parser.push(chunk));
}

describe('FE-CHAT-13 buffered SSE parser', () => {
  it('fe_chat_13_an_event_split_across_chunks_is_delivered_once_when_complete', () => {
    const parser = new SseParser();
    expect(parser.push('event: del')).toEqual([]);
    expect(parser.push('ta\ndata: {"te')).toEqual([]);
    expect(parser.push('xt":"Hi"}\n')).toEqual([]);
    expect(parser.push('\n')).toEqual([{ event: 'delta', data: '{"text":"Hi"}' }]);
  });

  it('fe_chat_13_two_events_in_one_chunk_come_out_in_order', () => {
    const out = parseAll([
      'event: delta\ndata: {"text":"a"}\n\nevent: delta\ndata: {"text":"b"}\n\n',
    ]);
    expect(out.map((m) => m.data)).toEqual(['{"text":"a"}', '{"text":"b"}']);
  });

  it('fe_chat_13_comment_keepalives_are_never_events', () => {
    const out = parseAll([
      ': keepalive\n\n',
      'event: delta\ndata: {"text":"a"}\n\n',
      ': keepalive\n\n',
    ]);
    expect(out).toEqual([{ event: 'delta', data: '{"text":"a"}' }]);
  });

  it('fe_chat_13_crlf_line_ends_work_even_when_the_pair_is_split_between_chunks', () => {
    const out = parseAll(['event: done\r', '\ndata: {"a":1}\r\n\r', '\n']);
    expect(out).toEqual([{ event: 'done', data: '{"a":1}' }]);
  });

  it('fe_chat_13_multi_line_data_is_joined_and_a_block_without_data_is_dropped', () => {
    const out = parseAll(['event: x\n\n', 'data: one\ndata: two\n\n']);
    expect(out).toEqual([{ event: 'message', data: 'one\ntwo' }]);
  });

  it('fe_chat_13_half_an_event_at_the_end_of_the_input_is_dropped', () => {
    const parser = new SseParser();
    expect(parser.push('event: delta\ndata: {"text":"a')).toEqual([]);
    parser.finish();
    expect(parser.push('\n\n')).toEqual([]);
  });
});

describe('readSseBody', () => {
  it('fe_chat_13_a_multibyte_character_split_between_chunks_is_decoded_whole', async () => {
    const bytes = new TextEncoder().encode('event: delta\ndata: {"text":"שלום"}\n\n');
    const cut = bytes.indexOf(0xd7) + 1; // inside the first two-byte letter
    const seen: SseMessage[] = [];
    const response = sseResponse([bytes.slice(0, cut), bytes.slice(cut)]);
    const finished = await readSseBody(response.body as ReadableStream<Uint8Array>, (m) => {
      seen.push(m);
    });
    expect(finished).toBe(true);
    expect(JSON.parse(seen[0]?.data ?? '{}')).toEqual({ text: 'שלום' });
  });

  it('stops reading when the callback returns false', async () => {
    const response = sseResponse(['event: a\ndata: 1\n\nevent: b\ndata: 2\n\n']);
    const seen: string[] = [];
    const finished = await readSseBody(response.body as ReadableStream<Uint8Array>, (m) => {
      seen.push(m.event);
      return false;
    });
    expect(finished).toBe(false);
    expect(seen).toEqual(['a']);
  });

  it('an already aborted signal reads nothing', async () => {
    const response = sseResponse(['event: a\ndata: 1\n\n']);
    const abort = new AbortController();
    abort.abort();
    const seen: string[] = [];
    const finished = await readSseBody(
      response.body as ReadableStream<Uint8Array>,
      (m) => {
        seen.push(m.event);
      },
      abort.signal,
    );
    expect(finished).toBe(false);
    expect(seen).toEqual([]);
  });
});
