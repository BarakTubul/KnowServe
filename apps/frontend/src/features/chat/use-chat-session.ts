import { useCallback, useEffect, useReducer, useRef } from 'react';
import { ApiError } from '@/lib/api/errors';
import { INITIAL_STATE, chatReducer, type ChatState } from './chat-state';
import { stopAnswer } from './chat-api';
import { streamChat, type ChatStreamEvent } from './chat-stream';

interface Options {
  /** The conversation id in the address (`/chat/:id`), if any. */
  routeConversationId: string | undefined;
  /** A new conversation learned its id from the `searching` event. */
  onConversationCreated: (id: string) => void;
  /** A stream ended in any way: refresh the list, the status and the quota. */
  onSettled: (outcome: { errorCode: string | null }) => void;
}

export const MAX_MESSAGE_CHARS = 2000;

/**
 * State of the open conversation and the one stream it may run (FE-CHAT-02, 03, 06, 10). The view and
 * the stream live and die together: leaving the page, opening another conversation, a department
 * switch (the page remounts) and a logout abort the stream, so nothing writes into a closed view.
 */
export function useChatSession({ routeConversationId, onConversationCreated, onSettled }: Options) {
  const [state, dispatch] = useReducer(chatReducer, {
    ...INITIAL_STATE,
    conversationId: routeConversationId ?? null,
    loaded: routeConversationId === undefined,
  } satisfies ChatState);
  const stateRef = useRef(state);
  const controller = useRef<AbortController | null>(null);
  const callbacks = useRef({ onConversationCreated, onSettled });

  useEffect(() => {
    stateRef.current = state;
    callbacks.current = { onConversationCreated, onSettled };
  });

  // The address changed to a conversation that is not the one on screen: open it. A conversation this
  // session just created already matches its address, so the running stream is left alone.
  const lastRoute = useRef(routeConversationId);
  useEffect(() => {
    if (lastRoute.current === routeConversationId) return;
    lastRoute.current = routeConversationId;
    if ((stateRef.current.conversationId ?? undefined) === routeConversationId) return;
    controller.current?.abort();
    controller.current = null;
    dispatch({ type: 'open', conversationId: routeConversationId ?? null });
  }, [routeConversationId]);

  useEffect(
    () => () => {
      controller.current?.abort();
    },
    [],
  );

  const streaming = state.phase !== 'idle';

  const send = useCallback((raw: string) => {
    const text = raw.trim();
    if (text === '' || text.length > MAX_MESSAGE_CHARS || controller.current) return false;
    const abort = new AbortController();
    controller.current = abort;
    dispatch({
      type: 'send',
      text,
      userKey: globalThis.crypto.randomUUID(),
      assistantKey: globalThis.crypto.randomUUID(),
    });
    const onEvent = (event: ChatStreamEvent) => {
      if (abort.signal.aborted) return;
      switch (event.type) {
        case 'searching':
          dispatch({ type: 'searching', conversationId: event.conversationId });
          if (stateRef.current.conversationId !== event.conversationId) {
            callbacks.current.onConversationCreated(event.conversationId);
          }
          break;
        case 'generating':
          dispatch({ type: 'generating' });
          break;
        case 'delta':
          dispatch({ type: 'delta', text: event.text });
          break;
        case 'done':
          dispatch({ type: 'done', text: event.text, citations: event.citations });
          break;
        case 'error':
          dispatch({ type: 'fail', code: event.code });
          break;
        case 'malformed':
          // Data that fails validation is never shown as answer text (FE-CHAT-13).
          dispatch({ type: 'fail', code: 'MALFORMED_STREAM' });
          break;
      }
    };
    const conversationId = stateRef.current.conversationId;
    void (async () => {
      let errorCode: string | null = null;
      try {
        let failed = false;
        const outcome = await streamChat(
          conversationId ? { conversation_id: conversationId, message: text } : { message: text },
          (event) => {
            if (event.type === 'error') {
              failed = true;
              errorCode = event.code;
            } else if (event.type === 'malformed') {
              failed = true;
              errorCode = 'MALFORMED_STREAM';
            }
            onEvent(event);
          },
          abort.signal,
        );
        if (outcome === 'ended' && !failed) {
          errorCode = 'STREAM_ENDED';
          if (!abort.signal.aborted) dispatch({ type: 'fail', code: 'STREAM_ENDED' });
        }
        if (outcome === 'aborted') return;
      } catch (error) {
        errorCode = error instanceof ApiError ? error.code : 'NETWORK_ERROR';
        const retryAfterSeconds =
          error instanceof ApiError ? (error.retryAfterSeconds ?? null) : null;
        if (!abort.signal.aborted) dispatch({ type: 'fail', code: errorCode, retryAfterSeconds });
      }
      if (controller.current === abort) controller.current = null;
      if (!abort.signal.aborted) callbacks.current.onSettled({ errorCode });
    })();
    return true;
  }, []);

  /**
   * Stop (FE-CHAT-10, CHAT-12): tell the server to stop the answer, abort the request and keep the
   * partial text, marked as stopped. The server call is needed because in production the closed
   * request never reaches the API; before the `searching` event there is no conversation id yet
   * and only the abort is sent. A failed stop call changes nothing on screen.
   */
  const stop = useCallback(() => {
    const current = controller.current;
    if (!current) return;
    controller.current = null;
    const conversationId = stateRef.current.conversationId;
    if (conversationId) void stopAnswer(conversationId).catch(() => undefined);
    current.abort();
    dispatch({ type: 'stop' });
    callbacks.current.onSettled({ errorCode: null });
  }, []);

  return { state, dispatch, streaming, send, stop };
}
