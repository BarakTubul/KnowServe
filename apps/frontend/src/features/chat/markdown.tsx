import ReactMarkdown from 'react-markdown';

/**
 * Assistant text as markdown WITHOUT raw HTML (FE-CHAT-05, SEC-12). `skipHtml` drops any HTML the model
 * writes, so a `<script>` never becomes an element. Images are dropped too: a remote image URL in a model
 * answer would be a request to a host the model chose. The default URL filter already rejects
 * `javascript:` links, and links open in a new tab without a referrer.
 */
export function Markdown({ text }: { text: string }) {
  return (
    <div className="flex flex-col gap-2 break-words [&_code]:rounded [&_code]:bg-muted [&_code]:px-1 [&_ol]:list-decimal [&_ol]:ps-6 [&_pre]:overflow-x-auto [&_pre]:rounded [&_pre]:bg-muted [&_pre]:p-2 [&_ul]:list-disc [&_ul]:ps-6">
      <ReactMarkdown
        skipHtml
        disallowedElements={['img']}
        components={{
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="underline">
              {children}
            </a>
          ),
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}
