import { Link } from 'react-router-dom';
import { Alert } from '@/components/ui/alert';
import {
  citationHref,
  hideUnvalidatedMarkers,
  type ViewCitation,
  type ViewMessage,
} from './chat-state';
import { failureText, type ChatCatalog } from './chat-messages';
import { Markdown } from './markdown';

function Citations({ citations, text }: { citations: ViewCitation[]; text: ChatCatalog }) {
  if (citations.length === 0) return null;
  return (
    <div data-testid="chat-citations" className="flex flex-col gap-1 border-t border-border pt-2">
      <h3 className="text-xs font-medium text-muted-foreground">{text.sources}</h3>
      <ul className="flex flex-col gap-1 text-sm">
        {citations.map((citation) => {
          const href = citationHref(citation);
          if (href === null) {
            // Access was lost: no link, page, title or content, only a note (CHAT-15, OPEN-11).
            return (
              <li key={citation.label} data-testid="chat-citation-unavailable">
                <span className="text-muted-foreground">
                  {citation.label}: {text.sourceUnavailable}
                </span>
              </li>
            );
          }
          if (citation.earlierVersion) {
            // The cited version was replaced: the current document, no page and no quote (CHAT-15).
            return (
              <li key={`${citation.label}-${citation.documentId}-earlier`}>
                <Link to={href} data-testid="chat-citation-earlier" className="underline">
                  {citation.label}: {text.sourceEarlierVersion(citation.title ?? '')}
                </Link>
              </li>
            );
          }
          return (
            <li key={`${citation.label}-${citation.documentId}-${citation.page}`}>
              <Link to={href} data-testid="chat-citation" className="underline">
                {citation.label}: {text.sourcePage(citation.title ?? '', citation.page ?? 1)}
              </Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** One message. User text keeps its whitespace and is never parsed; assistant text is markdown (FE-CHAT-05). */
export function MessageView({ message, text }: { message: ViewMessage; text: ChatCatalog }) {
  if (message.role === 'user') {
    return (
      <li data-testid="chat-message-user" className="flex flex-col gap-1 self-end">
        <span className="text-xs font-medium text-muted-foreground">{text.you}</span>
        <p className="whitespace-pre-wrap break-words rounded-md bg-muted px-3 py-2 text-sm">
          {message.content}
        </p>
      </li>
    );
  }
  const streaming = message.status === 'streaming';
  const shown = streaming ? hideUnvalidatedMarkers(message.content) : message.content;
  return (
    <li
      data-testid="chat-message-assistant"
      data-status={message.status}
      className="flex flex-col gap-2"
    >
      <span className="text-xs font-medium text-muted-foreground">{text.assistant}</span>
      {shown !== '' && (
        <div data-testid="chat-answer" className="text-sm">
          <Markdown text={shown} />
        </div>
      )}
      {message.status === 'aborted' && (
        <p data-testid="chat-stopped" className="text-xs text-muted-foreground">
          {text.stopped}
        </p>
      )}
      {message.status === 'failed' && (
        <Alert variant="error" data-testid="chat-message-failed">
          {failureText(message.failureCode ?? 'GENERATION_FAILED', message.retryAfterSeconds, text)}
        </Alert>
      )}
      <Citations citations={message.citations} text={text} />
    </li>
  );
}
