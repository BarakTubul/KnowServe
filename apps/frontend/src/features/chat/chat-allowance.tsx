import type { ChatStatus } from './chat-api';
import type { ChatCatalog } from './chat-messages';

/**
 * Below this many messages left, the message cap is shown next to the allowance. With a cap of 200 the
 * cost allowance almost always runs out first, so a large count would only suggest more chat than the
 * allowance leaves.
 */
export const MESSAGES_LEFT_SHOWN_BELOW = 20;

/**
 * What is left of today's chat (M6-AC12). Users answered by the pipeline keep "X of Y questions left";
 * users answered by the conversational design see the cost allowance as a percentage, as a meter with a
 * text label, and the messages left once few remain. Until the allowance is reported (it is `null`
 * before M6-04) nothing is shown for them: the pipeline question count does not apply to them.
 */
export function ChatAllowance({ status, text }: { status: ChatStatus; text: ChatCatalog }) {
  // An older API sends no mode: that is the pipeline.
  const conversational = (status.mode as ChatStatus['mode'] | undefined) === 'conversational';
  if (!conversational) {
    return (
      <p data-testid="chat-remaining" className="text-xs text-muted-foreground">
        {text.remaining(status.remaining_today, status.limit)}
      </p>
    );
  }
  const percentRaw = status.allowance_percent_left;
  if (percentRaw === null || percentRaw === undefined) return null;
  const percent = Math.min(100, Math.max(0, Math.floor(percentRaw)));
  const label = text.allowanceLeft(percent);
  const messagesLeft = status.messages_left;
  const showMessages =
    messagesLeft !== null && messagesLeft !== undefined && messagesLeft < MESSAGES_LEFT_SHOWN_BELOW;
  return (
    <div data-testid="chat-allowance" className="flex flex-col gap-1 text-xs text-muted-foreground">
      {/* A native meter: an accessible name, a value and a text alternative; it follows the direction of the page. */}
      <meter
        min={0}
        max={100}
        low={20}
        optimum={100}
        value={percent}
        aria-label={text.allowanceLabel}
        aria-valuetext={label}
        data-testid="chat-allowance-meter"
        className="h-2 w-full max-w-xs"
      />
      <p data-testid="chat-allowance-text">
        {label}
        {showMessages && (
          <>
            {' · '}
            <span data-testid="chat-messages-left">{text.messagesLeft(messagesLeft)}</span>
          </>
        )}
      </p>
    </div>
  );
}
