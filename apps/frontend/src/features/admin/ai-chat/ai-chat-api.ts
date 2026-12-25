import { call, createApiClient, type ApiClient } from '@/lib/api/client';
import type { components } from '@/lib/api/schema';

export type AiChatSetting = components['schemas']['AiChatSettingResponse'];
export type AiChatState = AiChatSetting['state'];

/** From the most restrictive to the least: moving right opens chat to more people (ADM-19). */
export const AI_CHAT_STATES: readonly AiChatState[] = ['disabled', 'admin_only', 'enabled'];

/** True when `next` lets more identities use chat than `current` does. */
export function isLessRestrictive(current: AiChatState, next: AiChatState): boolean {
  return AI_CHAT_STATES.indexOf(next) > AI_CHAT_STATES.indexOf(current);
}

/** `GET /v1/admin/ai-chat` (ADM-19): the three-state setting and the emergency override beside it. */
export function getAiChatSetting(client: ApiClient = createApiClient()): Promise<AiChatSetting> {
  return call<AiChatSetting>(() => client.GET('/v1/admin/ai-chat'));
}

/** `PUT /v1/admin/ai-chat`: idempotent; the server writes the audit event. */
export function setAiChatSetting(
  state: AiChatState,
  client: ApiClient = createApiClient(),
): Promise<AiChatSetting> {
  return call<AiChatSetting>(() => client.PUT('/v1/admin/ai-chat', { body: { state } }));
}

export type AiChatMode = AiChatSetting['mode'];

/** How chat answers (M6, CHAT-20): from the tested pipeline to the conversational design for everyone. */
export const AI_CHAT_MODES: readonly AiChatMode[] = [
  'pipeline',
  'conversational_admins',
  'conversational_all',
];

/**
 * `PUT /v1/admin/ai-chat` with the mode only (M6-AC13): the state is left as it is. Idempotent; the
 * server audits it as `admin.ai_chat_mode.set`, and it applies from the next message.
 */
export function setAiChatMode(
  mode: AiChatMode,
  client: ApiClient = createApiClient(),
): Promise<AiChatSetting> {
  return call<AiChatSetting>(() => client.PUT('/v1/admin/ai-chat', { body: { mode } }));
}
