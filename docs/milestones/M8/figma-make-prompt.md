# Prompt for Figma Make (M8 UI enhancement)

Written 2026-12-22 for the Owner to paste into Figma Make (OPEN-38, M8 decision 1). Figma Make produces the design and frontend code; Claude Code then reads the result through the Figma MCP and ports it into `apps/frontend`. The prompt gives context and the functional needs only, and deliberately sets no visual direction. It contains no personal details, URLs, keys or account data.

Copy everything below the line.

---

Design and build the complete frontend for **KnowServe**, a web app that lets employees of a company ask questions about the company's internal documents and get answers with citations. You have full creative freedom over the visual direction, layout, navigation, typography, colour, motion and component design. The current app is plain and functional; do not imitate it. Surprise me. Everything below describes what the product does and what each screen must support, not how it should look.

## The product

- A company uploads its internal documents (PDFs and similar): policies, handbooks, procedures, budgets, runbooks.
- Every document belongs to one or more **departments** (for example Engineering, Finance, Legal, HR). A user only ever sees documents of the department they are currently working in. This is the core trust promise of the product: people must always understand which department they are in and why they can or cannot see something.
- Users ask questions in a chat. An AI assistant searches the documents they are allowed to read and answers **only from those documents**, with numbered citations that open the exact source. If the documents do not contain the answer, it says so instead of guessing. It can also make small talk, explain what it can do, and rework its own earlier answers (shorter, simpler, translated), and it politely says when a request is off-topic.
- The app works in **English and Hebrew**. Hebrew is right-to-left, and a single conversation may mix both languages. Every screen must work fully mirrored for RTL.

## Who uses it

- **Demo visitor:** tries the product instantly without an account, with sample documents and a small daily usage allowance. Can convert to a registered account and keep their conversations.
- **Registered employee:** signs in with email and password or Google, belongs to one or more departments, can switch the active department.
- **Admin:** one per organization; manages documents and the AI chat settings.

## Screens and what each must support

1. **Landing / status:** what KnowServe is, a "Try the demo" path and a sign-in path. Also shows whether the service is up.
2. **Sign in and sign up:** email and password, Google sign-in, password reset, email verification, and the account action page (reset or verification link succeeded, expired, or invalid). Demo-to-registered conversion.
3. **Home / dashboard:** the user's starting point after sign-in: their current department, a way to switch department, recent conversations, quick access to chat and documents.
4. **Chat (the most important screen):**
   - A list of the user's conversations (new, rename, delete), scoped to the current department.
   - The conversation itself: the user's messages and the assistant's answers, streaming in word by word.
   - Visible progress states while answering: searching the documents, then writing the answer.
   - Citations inside answers as numbered markers. Each opens its source (document title, page) and can jump to it in the document viewer. A citation can also be shown as "unavailable" (the user lost access) or "from an earlier version" (the document was replaced since).
   - A Stop button while an answer is being written; a stopped answer is marked as stopped.
   - A daily usage allowance shown as a gentle meter (percentage left), with a clear message when the limit is reached and when it resets.
   - Clear, friendly states for: chat turned off by the admin, chat temporarily unavailable, answer not found in the documents, an error during an answer, and an empty conversation (suggest what to ask).
   - Answers can contain formatted text (lists, bold, tables).
5. **Document library:** the documents of the current department: title, type, last updated, and status. For documents owned by another department but shared with this one, make it obvious that they are shared, so nobody mistakes it for a permissions error.
6. **Document viewer:** a PDF viewer that opens at the cited page, with document details alongside.
7. **Admin: documents:**
   - Upload documents (single files and a ZIP of many) and choose which departments can access each.
   - Processing status per document: queued, processing, ready, failed with a reason, and retry.
   - Replace a document with a new version (the current version stays live until the new one is ready), roll back to the previous version within 7 days.
   - Delete a document (it disappears for everyone at once) and a "Recently deleted" area with restore for 7 days, after which it is removed for good.
   - Show which departments can access each document.
8. **Admin: AI chat settings:** who may use chat (off, admins only, everyone) and which answering design is active, each change confirmed before it applies.
9. **Not found** page.

## Qualities that matter

- **Trust and clarity:** the current department, why something is visible or not, where an answer came from, and what is still loading must always be obvious.
- **Accessibility:** keyboard navigation everywhere, visible focus, screen-reader labels, sufficient contrast, reduced-motion support.
- **Responsive:** works well on desktop and on a phone.
- **Every state designed:** empty, loading, error, success, long content, and Hebrew RTL, for every screen.
- Use realistic sample content for a fictional company (no real people or companies).

## New ideas are welcome

Everything above exists in the product today. If you see a feature that would make it clearly better (for example searching and filtering the library, highlighting the cited passage in the viewer, or suggested follow-up questions), include it, but mark it visibly as a new idea so we can decide whether to build the backend for it.

## Output

- A working, navigable frontend covering all the screens and states above, with sample data in place of a real backend.
- If it suits you, React with TypeScript is easiest for us to integrate, but choose whatever produces the best result.
- Keep the screens and components cleanly separated so each can be integrated on its own.
