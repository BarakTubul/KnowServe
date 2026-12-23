import { useMutation, useQueryClient, type QueryKey } from '@tanstack/react-query';
import { useState } from 'react';
import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { useLanguage } from '@/lib/i18n/language-context';
import { describeAdminError } from '../admin-error-messages';
import { ModalDialog } from '../modal-dialog';
import { AI_CHAT_MODES, setAiChatMode, type AiChatMode, type AiChatSetting } from './ai-chat-api';
import { aiChatCatalog } from './ai-chat-messages';

interface AiChatModeControlProps {
  setting: AiChatSetting;
  /** The query that holds the setting; a saved change replaces it with the server's answer. */
  queryKey: QueryKey;
}

function formatChanged(value: string, language: string): string | null {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  return new Intl.DateTimeFormat(language === 'he' ? 'he-IL' : 'en-GB', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

/**
 * The chat mode (M6-AC13, FE-ADM-15, CHAT-20): how chat answers, beside the state that says who may
 * chat. Every change asks first, because it changes the answers people get from their next message on;
 * only the mode is sent (`PUT /v1/admin/ai-chat` with `{mode}`), with the CSRF header the client adds.
 */
export function AiChatModeControl({ setting, queryKey }: AiChatModeControlProps) {
  const { language } = useLanguage();
  const text = aiChatCatalog(language);
  const queryClient = useQueryClient();
  const [pending, setPending] = useState<AiChatMode | null>(null);
  const [saved, setSaved] = useState(false);

  const change = useMutation({
    mutationFn: (mode: AiChatMode) => setAiChatMode(mode),
    onMutate: () => setSaved(false),
    onSuccess: (next) => {
      queryClient.setQueryData(queryKey, next);
      setSaved(true);
    },
  });

  // An older API answer without a mode means the pipeline (a missing value counts as `pipeline`).
  const current: AiChatMode =
    (setting.mode as AiChatMode | undefined) === undefined ? 'pipeline' : setting.mode;
  const changedAt = setting.mode_updated_at
    ? formatChanged(setting.mode_updated_at, language)
    : null;

  return (
    <section
      data-testid="ai-chat-mode"
      aria-labelledby="ai-chat-mode-title"
      className="flex flex-col gap-3 border-t border-border pt-3"
    >
      <h3 id="ai-chat-mode-title" className="text-base font-semibold">
        {text.mode.title}
      </h3>
      <p className="text-sm text-muted-foreground">{text.mode.intro}</p>
      <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
        <div className="flex gap-2">
          <dt>{text.mode.current}:</dt>
          <dd data-testid="ai-chat-mode-current" data-mode={current} className="font-medium">
            {text.mode.modes[current].label}
          </dd>
        </div>
        <div className="flex gap-2">
          <dt>{text.mode.updatedAt}:</dt>
          <dd data-testid="ai-chat-mode-updated" className="font-medium">
            {changedAt ?? text.mode.neverChanged}
          </dd>
        </div>
      </dl>
      <ul className="flex flex-col gap-2">
        {AI_CHAT_MODES.map((mode) => {
          const label = text.mode.modes[mode].label;
          const isCurrent = mode === current;
          return (
            <li key={mode} className="flex flex-wrap items-center gap-3">
              <Button
                type="button"
                variant={isCurrent ? 'default' : 'outline'}
                size="sm"
                data-testid={`ai-chat-mode-set-${mode}`}
                aria-pressed={isCurrent}
                aria-label={text.mode.select(label)}
                aria-describedby={`ai-chat-mode-desc-${mode}`}
                disabled={isCurrent || change.isPending}
                onClick={() => setPending(mode)}
              >
                {isCurrent ? `${label} (${text.currentBadge})` : label}
              </Button>
              <span id={`ai-chat-mode-desc-${mode}`} className="text-sm text-muted-foreground">
                {text.mode.modes[mode].description}
              </span>
            </li>
          );
        })}
      </ul>
      {change.isPending && <p role="status">{text.saving}</p>}
      {change.isError && (
        <Alert variant="error" data-testid="ai-chat-mode-save-error">
          {describeAdminError(change.error, language)}
        </Alert>
      )}
      {saved && !change.isPending && (
        <Alert variant="success" data-testid="ai-chat-mode-saved">
          {text.mode.saved}
        </Alert>
      )}
      {pending && (
        <ModalDialog
          title={text.mode.confirmTitle}
          onClose={() => setPending(null)}
          testId="ai-chat-mode-confirm"
        >
          <p className="text-sm">
            {text.mode.confirmBody(text.mode.modes[current].label, text.mode.modes[pending].label)}
          </p>
          <p className="text-sm text-muted-foreground">{text.mode.modes[pending].description}</p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setPending(null)}>
              {text.cancel}
            </Button>
            <Button
              type="button"
              onClick={() => {
                change.mutate(pending);
                setPending(null);
              }}
            >
              {text.mode.confirm}
            </Button>
          </div>
        </ModalDialog>
      )}
    </section>
  );
}
