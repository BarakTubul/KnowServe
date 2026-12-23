import type { ConversationMessage } from './chat-api';
import type { DoneCitation } from './chat-stream';

export type MessageStatus = 'done' | 'streaming' | 'failed' | 'aborted';

/**
 * A citation as the view shows it: a link when `available`, a plain "no longer available" note otherwise.
 * `earlierVersion` (M5, CHAT-15): the cited revision was replaced, so the link goes to the current
 * document without a page target.
 */
export interface ViewCitation {
  label: string;
  available: boolean;
  earlierVersion: boolean;
  documentId: string | null;
  page: number | null;
  title: string | null;
}

export interface ViewMessage {
  key: string;
  role: 'user' | 'assistant';
  content: string;
  status: MessageStatus;
  failureCode: string | null;
  /** Seconds from the Retry-After header of a refusal before the stream opened, if any. */
  retryAfterSeconds: number | null;
  citations: ViewCitation[];
}

export type Phase = 'idle' | 'searching' | 'generating';

export interface ChatState {
  /** The conversation on screen; null for a new chat that has not been created yet. */
  conversationId: string | null;
  /** History for `conversationId` is in `messages` (false while it loads). */
  loaded: boolean;
  messages: ViewMessage[];
  phase: Phase;
}

export const INITIAL_STATE: ChatState = {
  conversationId: null,
  loaded: true,
  messages: [],
  phase: 'idle',
};

export type ChatAction =
  | { type: 'open'; conversationId: string | null }
  | { type: 'loaded'; messages: ConversationMessage[] }
  | { type: 'send'; text: string; userKey: string; assistantKey: string }
  | { type: 'searching'; conversationId: string }
  | { type: 'generating' }
  | { type: 'delta'; text: string }
  | { type: 'done'; text: string; citations: DoneCitation[] }
  | { type: 'fail'; code: string; retryAfterSeconds?: number | null }
  | { type: 'stop' };

function fromServer(message: ConversationMessage): ViewMessage {
  return {
    key: message.id,
    role: message.role,
    content: message.content,
    status: message.status,
    failureCode: message.failure_code ?? null,
    retryAfterSeconds: null,
    citations: message.citations.map((c) => {
      if (c.available && c.earlier_version && c.document_id != null) {
        // Replaced since the answer: link to the current document, never to the old page (OPEN-11).
        return {
          label: c.label,
          available: true,
          earlierVersion: true,
          documentId: c.document_id,
          page: null,
          title: c.title ?? null,
        };
      }
      return {
        label: c.label,
        // A citation without all of its parts cannot be linked, whatever `available` says.
        available: c.available && c.document_id != null && c.page != null,
        earlierVersion: false,
        documentId: c.available ? (c.document_id ?? null) : null,
        page: c.available ? (c.page ?? null) : null,
        title: c.available ? (c.title ?? null) : null,
      };
    }),
  };
}

/** Change the last message, which is the assistant message being written. */
function patchLast(state: ChatState, patch: (m: ViewMessage) => ViewMessage): ChatState {
  const last = state.messages.at(-1);
  if (!last || last.role !== 'assistant') return state;
  return { ...state, messages: [...state.messages.slice(0, -1), patch(last)] };
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case 'open':
      return {
        conversationId: action.conversationId,
        loaded: action.conversationId === null,
        messages: [],
        phase: 'idle',
      };
    case 'loaded':
      return { ...state, loaded: true, messages: action.messages.map(fromServer) };
    case 'send':
      return {
        ...state,
        phase: 'searching',
        messages: [
          ...state.messages,
          {
            key: action.userKey,
            role: 'user',
            content: action.text,
            status: 'done',
            failureCode: null,
            retryAfterSeconds: null,
            citations: [],
          },
          {
            key: action.assistantKey,
            role: 'assistant',
            content: '',
            status: 'streaming',
            failureCode: null,
            retryAfterSeconds: null,
            citations: [],
          },
        ],
      };
    case 'searching':
      return { ...state, conversationId: action.conversationId, loaded: true };
    case 'generating':
      return { ...state, phase: 'generating' };
    case 'delta':
      return patchLast(state, (m) => ({ ...m, content: m.content + action.text }));
    case 'done':
      return {
        ...patchLast(state, (m) => ({
          ...m,
          content: action.text,
          status: 'done',
          citations: action.citations.map((c) => ({
            label: c.label,
            available: true,
            earlierVersion: false,
            documentId: c.document_id,
            page: c.page,
            title: c.title,
          })),
        })),
        phase: 'idle',
      };
    case 'fail':
      // The partial text stays visible; only its status changes.
      return {
        ...patchLast(state, (m) => ({
          ...m,
          status: 'failed',
          failureCode: action.code,
          retryAfterSeconds: action.retryAfterSeconds ?? null,
        })),
        phase: 'idle',
      };
    case 'stop':
      return {
        ...patchLast(state, (m) => (m.status === 'streaming' ? { ...m, status: 'aborted' } : m)),
        phase: 'idle',
      };
  }
}

/** Where a citation links to (DOC-09). The id is encoded so a hostile value cannot change the path. */
export function citationHref(citation: ViewCitation): string | null {
  if (!citation.available || citation.documentId === null) return null;
  if (citation.earlierVersion) return `/documents/${encodeURIComponent(citation.documentId)}`;
  if (citation.page === null) return null;
  return `/documents/${encodeURIComponent(citation.documentId)}?page=${citation.page}`;
}

/**
 * While streaming, a label such as `[S1]` can appear before the server has checked it. It is removed from
 * the shown text (also a half-written one at the end) until `done` brings the validated text (M4 plan 7.3).
 */
export function hideUnvalidatedMarkers(text: string): string {
  return text.replace(/ ?\[S\d+\]/g, '').replace(/ ?\[S?\d*$/, '');
}
