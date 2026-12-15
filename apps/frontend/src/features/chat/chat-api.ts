import { call, createApiClient, type ApiClient } from '@/lib/api/client';
import type { components } from '@/lib/api/schema';

export type Conversation = components['schemas']['ConversationOut'];
export type ConversationPage = components['schemas']['ConversationListResponse'];
export type ConversationDetail = components['schemas']['ConversationDetail'];
export type ConversationMessage = components['schemas']['ConversationMessageOut'];
export type ConversationCitation = components['schemas']['ConversationCitationOut'];
export type ChatStatus = components['schemas']['ChatStatusResponse'];
export type ChatStatusReason = ChatStatus['reason'];

export const CONVERSATION_PAGE_SIZE = 20;

/** `GET /v1/conversations` (CHAT-14): the caller's conversations in the active department. */
export function listConversations(
  params: { q: string; cursor: string | null; limit?: number },
  client: ApiClient = createApiClient(),
): Promise<ConversationPage> {
  return call<ConversationPage>(() =>
    client.GET('/v1/conversations', {
      params: {
        query: {
          q: params.q || null,
          cursor: params.cursor,
          limit: params.limit ?? CONVERSATION_PAGE_SIZE,
        },
      },
    }),
  );
}

/** `GET /v1/conversations/{id}`: persisted history; citations are re-checked by the server (CHAT-15). */
export function getConversation(
  id: string,
  client: ApiClient = createApiClient(),
): Promise<ConversationDetail> {
  return call<ConversationDetail>(() =>
    client.GET('/v1/conversations/{conversation_id}', {
      params: { path: { conversation_id: id } },
    }),
  );
}

export function renameConversation(
  id: string,
  title: string,
  client: ApiClient = createApiClient(),
): Promise<Conversation> {
  return call<Conversation>(() =>
    client.PATCH('/v1/conversations/{conversation_id}', {
      params: { path: { conversation_id: id } },
      body: { title },
    }),
  );
}

export function deleteConversation(
  id: string,
  client: ApiClient = createApiClient(),
): Promise<void> {
  return call<void>(
    () =>
      client.DELETE('/v1/conversations/{conversation_id}', {
        params: { path: { conversation_id: id } },
      }),
    { empty: true },
  );
}

/**
 * `POST /v1/conversations/{id}/stop` (CHAT-12): ends the answer streaming in this conversation on the
 * server. In production closing the stream alone does not reach the API, so Stop sends both.
 * Idempotent: 204 also when nothing is streaming.
 */
export function stopAnswer(id: string, client: ApiClient = createApiClient()): Promise<void> {
  return call<void>(
    () =>
      client.POST('/v1/conversations/{conversation_id}/stop', {
        params: { path: { conversation_id: id } },
      }),
    { empty: true },
  );
}

/** `GET /v1/chat/status` (CHAT-17): reads only and consumes nothing. */
export function getChatStatus(client: ApiClient = createApiClient()): Promise<ChatStatus> {
  return call<ChatStatus>(() => client.GET('/v1/chat/status'));
}
