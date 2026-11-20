import { useState, type KeyboardEvent } from 'react';
import { Button } from '@/components/ui/button';
import type { ChatCatalog } from './chat-messages';
import { MAX_MESSAGE_CHARS } from './use-chat-session';

interface ComposerProps {
  text: ChatCatalog;
  streaming: boolean;
  /** The AI is unavailable (CHAT-17): the box is disabled and the explanation is shown beside it. */
  disabled: boolean;
  onSend: (message: string) => boolean;
  onStop: () => void;
}

/**
 * The question box (FE-CHAT-02): Enter sends, Shift+Enter inserts a newline, blank input cannot be
 * sent, and while an answer streams the box is disabled and only Stop works.
 */
export function Composer({ text, streaming, disabled, onSend, onStop }: ComposerProps) {
  const [draft, setDraft] = useState('');
  const blank = draft.trim() === '';
  const locked = streaming || disabled;

  function submit() {
    if (locked || blank) return;
    if (onSend(draft)) setDraft('');
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    submit();
  }

  return (
    <form
      data-testid="chat-composer"
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <label className="flex flex-col gap-1 text-sm">
        <span className="sr-only">{text.composerLabel}</span>
        <textarea
          value={draft}
          rows={3}
          maxLength={MAX_MESSAGE_CHARS}
          disabled={locked}
          placeholder={text.composerPlaceholder}
          aria-label={text.composerLabel}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
          className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
        />
      </label>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-muted-foreground">{text.composerHint}</p>
        {streaming ? (
          <Button type="button" variant="outline" onClick={onStop}>
            {text.stop}
          </Button>
        ) : (
          <Button type="submit" disabled={locked || blank}>
            {text.send}
          </Button>
        )}
      </div>
    </form>
  );
}
