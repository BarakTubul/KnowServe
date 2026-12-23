import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { Alert } from '@/components/ui/alert';
import { departmentKey, identityKey, useAuth } from '@/features/auth/auth-context';
import { useLanguage } from '@/lib/i18n/language-context';
import { getChatStatus, getConversation, type ChatStatusReason } from './chat-api';
import { ChatAllowance } from './chat-allowance';
import { allowanceResetTime, chatCatalog, chatErrorMessage } from './chat-messages';
import { Composer } from './composer';
import { MessageView } from './message-view';
import { useChatSession } from './use-chat-session';

interface ConversationViewProps {
  /** The conversation in the address, already checked against the active department. */
  conversationId: string | undefined;
  onCreated: (id: string) => void;
}

/** The conversational limits that reset at the start of the next UTC day (M6 decision 9). */
const RESETS_AT_UTC_MIDNIGHT: ReadonlySet<ChatStatusReason> = new Set<ChatStatusReason>([
  'user_allowance',
  'message_cap',
]);

export const conversationsKey = (identity: ReturnType<typeof useAuth>['identity']) =>
  departmentKey(identity, 'conversations');
export const chatStatusKey = (identity: ReturnType<typeof useAuth>['identity']) =>
  identityKey(identity, 'chat-status');

/** The open conversation: history, the streamed answer, the composer and the unavailable state. */
export function ConversationView({ conversationId, onCreated }: ConversationViewProps) {
  const { identity } = useAuth();
  const { language } = useLanguage();
  const text = chatCatalog(language);
  const queryClient = useQueryClient();
  const endRef = useRef<HTMLDivElement>(null);

  const { state, dispatch, streaming, send, stop } = useChatSession({
    routeConversationId: conversationId,
    onConversationCreated: onCreated,
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: conversationsKey(identity) });
      void queryClient.invalidateQueries({ queryKey: chatStatusKey(identity) });
    },
  });

  // History is read from the server each time a conversation is opened (CHAT-14): no cache, so a
  // citation revoked meanwhile shows as unavailable (CHAT-15).
  const history = useQuery({
    queryKey: departmentKey(identity, 'conversation', conversationId ?? 'none'),
    queryFn: () => getConversation(conversationId ?? ''),
    enabled:
      conversationId !== undefined && state.conversationId === conversationId && !state.loaded,
    gcTime: 0,
    retry: false,
  });
  useEffect(() => {
    if (history.data && history.data.id === state.conversationId && !state.loaded) {
      dispatch({ type: 'loaded', messages: history.data.messages });
    }
  }, [history.data, state.conversationId, state.loaded, dispatch]);

  // The AI state decides whether the box is usable (FE-CHAT-12). If the status itself cannot be read
  // the box stays usable: the stream route refuses with the real reason.
  const status = useQuery({
    queryKey: chatStatusKey(identity),
    queryFn: () => getChatStatus(),
    enabled: identity !== null,
    retry: false,
  });
  const unavailable = status.data?.available === false ? status.data.reason : null;

  // Show the newest message and the phase indicator (FE-CHAT-07).
  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: 'end' });
  }, [state.messages, state.phase]);

  const loading = !state.loaded && !history.isError;

  return (
    <section data-testid="chat-conversation" className="flex min-h-96 flex-1 flex-col gap-3">
      <div className="flex flex-1 flex-col gap-4 overflow-y-auto">
        {loading && <p role="status">{text.loadingConversation}</p>}
        {history.isError && (
          <Alert variant="error" data-testid="chat-history-error">
            {chatErrorMessage(history.error, text)}{' '}
            <Link to="/chat" className="underline">
              {text.newChat}
            </Link>
          </Alert>
        )}
        {state.loaded && state.messages.length === 0 && (
          <p data-testid="chat-empty" className="text-sm text-muted-foreground">
            {text.emptyConversation}
          </p>
        )}
        {state.messages.length > 0 && (
          <ul className="flex flex-col gap-4">
            {state.messages.map((message) => (
              <MessageView key={message.key} message={message} text={text} />
            ))}
          </ul>
        )}
        {state.phase !== 'idle' && (
          <p role="status" data-testid="chat-phase" className="text-sm text-muted-foreground">
            {state.phase === 'searching' ? text.phaseSearching : text.phaseGenerating}
          </p>
        )}
        <div ref={endRef} />
      </div>
      {unavailable !== null && (
        <Alert variant="info" data-testid="chat-unavailable">
          <strong className="block">{text.unavailableTitle}</strong>
          {text.unavailable[unavailable]}
          {RESETS_AT_UTC_MIDNIGHT.has(unavailable) && (
            <span data-testid="chat-available-again" className="block">
              {text.availableAgainAt(allowanceResetTime(language))}
            </span>
          )}
        </Alert>
      )}
      {status.data?.available === true && <ChatAllowance status={status.data} text={text} />}
      {!history.isError && (
        <Composer
          text={text}
          streaming={streaming}
          disabled={unavailable !== null || !state.loaded}
          onSend={send}
          onStop={stop}
        />
      )}
    </section>
  );
}
