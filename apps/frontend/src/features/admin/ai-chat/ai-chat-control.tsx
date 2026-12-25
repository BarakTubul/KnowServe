import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { identityKey, useAuth } from '@/features/auth/auth-context';
import { useLanguage } from '@/lib/i18n/language-context';
import { describeAdminError } from '../admin-error-messages';
import { ModalDialog } from '../modal-dialog';
import {
  AI_CHAT_STATES,
  getAiChatSetting,
  isLessRestrictive,
  setAiChatSetting,
  type AiChatState,
} from './ai-chat-api';
import { aiChatCatalog } from './ai-chat-messages';
import { AiChatModeControl } from './ai-chat-mode';

/**
 * Admin AI Chat state control (FE-ADM-14, ADM-19): the current state, the emergency override, one control
 * per state and a confirmation before a less restrictive move. Only an Admin sees it, and the API
 * answers 403 to anyone else anyway (SEC-15).
 */
export function AiChatControl() {
  const { identity } = useAuth();
  if (identity?.kind !== 'admin') return null;
  return <AiChatPanel />;
}

function AiChatPanel() {
  const { identity } = useAuth();
  const { language } = useLanguage();
  const text = aiChatCatalog(language);
  const queryClient = useQueryClient();
  const key = identityKey(identity, 'admin-ai-chat');
  const [pending, setPending] = useState<AiChatState | null>(null);
  const [saved, setSaved] = useState<'opened' | 'restricted' | null>(null);

  const setting = useQuery({ queryKey: key, queryFn: () => getAiChatSetting(), retry: false });
  const change = useMutation({
    mutationFn: (move: { from: AiChatState; to: AiChatState }) => setAiChatSetting(move.to),
    onMutate: () => setSaved(null),
    onSuccess: (next, move) => {
      queryClient.setQueryData(key, next);
      setSaved(isLessRestrictive(move.from, next.state) ? 'opened' : 'restricted');
    },
  });

  const current = setting.data?.state;

  function choose(state: AiChatState) {
    if (!current || state === current || change.isPending) return;
    if (isLessRestrictive(current, state)) setPending(state);
    else change.mutate({ from: current, to: state });
  }

  return (
    <section
      data-testid="ai-chat-control"
      aria-labelledby="ai-chat-title"
      className="flex flex-col gap-3 rounded-lg border border-border p-4"
    >
      <h2 id="ai-chat-title" className="text-lg font-semibold">
        {text.title}
      </h2>
      <p className="text-sm text-muted-foreground">{text.intro}</p>
      {setting.isPending && <p role="status">{text.loading}</p>}
      {setting.isError && (
        <Alert variant="error" data-testid="ai-chat-load-error">
          {describeAdminError(setting.error, language)}{' '}
          <button type="button" className="underline" onClick={() => void setting.refetch()}>
            {text.retry}
          </button>
        </Alert>
      )}
      {setting.data && (
        <>
          <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
            <div className="flex gap-2">
              <dt>{text.current}:</dt>
              <dd
                data-testid="ai-chat-current"
                data-state={setting.data.state}
                className="font-medium"
              >
                {text.states[setting.data.state].label}
              </dd>
            </div>
            <div className="flex gap-2">
              <dt>{text.overrideLabel}:</dt>
              <dd
                data-testid="ai-chat-override"
                data-active={setting.data.emergency_override_active}
                className="font-medium"
              >
                {setting.data.emergency_override_active ? text.overrideOn : text.overrideOff}
              </dd>
            </div>
          </dl>
          {setting.data.emergency_override_active && (
            <Alert variant="error" data-testid="ai-chat-override-note">
              {text.overrideNote}
            </Alert>
          )}
          <ul className="flex flex-col gap-2">
            {AI_CHAT_STATES.map((state) => {
              const label = text.states[state].label;
              const isCurrent = state === setting.data?.state;
              return (
                <li key={state} className="flex flex-wrap items-center gap-3">
                  <Button
                    type="button"
                    variant={isCurrent ? 'default' : 'outline'}
                    size="sm"
                    data-testid={`ai-chat-set-${state}`}
                    aria-pressed={isCurrent}
                    aria-label={text.select(label)}
                    disabled={isCurrent || change.isPending}
                    onClick={() => choose(state)}
                  >
                    {isCurrent ? `${label} (${text.currentBadge})` : label}
                  </Button>
                  <span className="text-sm text-muted-foreground">
                    {text.states[state].description}
                  </span>
                </li>
              );
            })}
          </ul>
        </>
      )}
      {change.isPending && <p role="status">{text.saving}</p>}
      {change.isError && (
        <Alert variant="error" data-testid="ai-chat-save-error">
          {describeAdminError(change.error, language)}
        </Alert>
      )}
      {saved && !change.isPending && (
        <Alert variant="success" data-testid="ai-chat-saved">
          {saved === 'restricted' ? text.savedRestrictive : text.saved}
        </Alert>
      )}
      {setting.data && <AiChatModeControl setting={setting.data} queryKey={key} />}
      {pending && current && (
        <ModalDialog
          title={text.confirmTitle}
          onClose={() => setPending(null)}
          testId="ai-chat-confirm"
        >
          <p className="text-sm">
            {text.confirmBody(text.states[current].label, text.states[pending].label)}
          </p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setPending(null)}>
              {text.cancel}
            </Button>
            <Button
              type="button"
              onClick={() => {
                change.mutate({ from: current, to: pending });
                setPending(null);
              }}
            >
              {text.confirm}
            </Button>
          </div>
        </ModalDialog>
      )}
    </section>
  );
}
