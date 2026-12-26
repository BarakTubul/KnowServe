# Frontend chat

**Status:** Target spec (M4; M6 additions FE-CHAT-14 and the 0-source part of FE-CHAT-03). Implemented in `apps/frontend/src/features/chat/` (M4-05a and M4-05b, see Current implementation, target) and tested against the mocked API. The backend routes it calls are now implemented (`../backend/chat.md`). It has not yet run against the real backend stream, the Pages proxy or production (M4-AC20). The legacy `/chat` page it replaces is not migrated.

## Target requirements
| ID | Requirement | Milestone |
|---|---|---|
| FE-CHAT-01 | A conversation list for the active department with title search, rename and delete. Opening a conversation loads its persisted history (CHAT-14). | M4 |
| FE-CHAT-02 | Enter sends and Shift+Enter inserts a newline. Empty or whitespace input cannot be sent. Input is disabled while streaming, except for the Stop button. | M4 |
| FE-CHAT-03 | Streaming renders the `searching` and `generating` phases and appends token deltas to the assistant message (CHAT-03). M6: in the conversational design `searching` still comes once and `generating` may report 0 sources; such an answer renders with no sources panel and no source count. No indicator per search (contract point 6). | M4, M6 |
| FE-CHAT-05 | Assistant messages render as markdown **without raw HTML**. User messages render as plain text with whitespace preserved. | M4 |
| FE-CHAT-06 | An `error` event or a network failure marks the assistant message as failed with a clear message and re-enables input. | M4 |
| FE-CHAT-07 | The view scrolls to the newest message and shows the phase indicator while waiting. | M4 |
| FE-CHAT-08 | A 401 during a stream follows FE-AUTH-05. | M4 |
| FE-CHAT-09 | Chat state (open conversation, drafts, multi-turn context) resets on logout and on department switch (SEC-10). | M4 |
| FE-CHAT-10 | **Stop** aborts the fetch with AbortController. The partial answer stays visible, marked "stopped" (CHAT-12). | M4 |
| FE-CHAT-11 | Citations render only from the validated `done` payload (CHAT-11), show filename + page, and link to `/documents/:id?page=N`. In history, saved answer text stays visible, while citations to revoked documents show as "source no longer available" with no link or content (CHAT-15, OPEN-11). | M4 |
| FE-CHAT-12 | When AI is unavailable or the budget is exhausted (CHAT-17), the input shows a disabled state with an explanation. History and documents stay usable, and sample conversations, if shown, are labeled. | M4 |
| FE-CHAT-13 | The SSE parser buffers partial lines across network chunks and handles several events per chunk. Malformed events are reported as errors and are never rendered as answer text. | M4 |
| FE-CHAT-14 | What is left of today's chat (M6-AC12, AUTH-36 revised). Users answered by the pipeline (`mode: "pipeline"` in `GET /v1/chat/status`) see "X of Y questions left today". Users answered by the conversational design see the cost allowance as a percentage left (`allowance_percent_left`), as a meter with a text label, and the messages left (`messages_left`) once fewer than 20 remain. The refusals `user_allowance` and `message_cap` disable the box with their message and say when chat is back (the start of the next UTC day, in local time); a `429` refusal of the stream shows its `Retry-After` time. English and Hebrew. | M6 |

### Retired IDs (do not reuse)
| ID | Was | Reason |
|---|---|---|
| FE-CHAT-04 | Client sends the last 20 messages as history | Conversations are now persisted server-side and context is built by the backend (CHAT-02, CHAT-14). |

## Required tests
| Req | Level | Scenario | Expected |
|---|---|---|---|
| FE-CHAT-01 | component | List, search, rename, delete with a mocked API | list updates; delete removes; the search filter works |
| FE-CHAT-02 | component | Enter / Shift+Enter / blank; while streaming | send / newline / no send; input disabled, Stop enabled |
| FE-CHAT-03 | component | Mock stream: searching → generating → 3 tokens → done | phase indicators, then concatenated text |
| FE-CHAT-05 | component | Assistant text with `<script>` and `**bold**` | no script element; bold rendered |
| FE-CHAT-06 | component | `error` event / fetch reject | failed state; input enabled |
| FE-CHAT-07 | component | New message while scrolled up; waiting state | scrolled to the newest; phase indicator visible |
| FE-CHAT-08 | unit | Stream response 401 | FE-AUTH-05 flow triggered |
| FE-CHAT-09 | component | Switch department mid-conversation | conversation closed; list reloaded for the new department |
| FE-CHAT-10 | component | Click Stop | abort signal fired; partial text kept and labeled |
| FE-CHAT-11 | component | `done` with 2 citations; history with a revoked citation | 2 links to `?page=N`; answer text shown, the revoked citation shown as unavailable with no link |
| FE-CHAT-12 | component | Budget-exhausted response | disabled input with an explanation |
| FE-CHAT-13 | unit | Event split across chunks; two events in one chunk; malformed data | correct events; error on malformed; nothing raw in the answer |
| FE-CHAT-14 | component | Pipeline status; status without a mode; conversational with 73%; few messages left; allowance not reported yet; status read again after an answer; Hebrew; `user_allowance` and `message_cap`; `429 QUOTA_EXCEEDED` with and without `Retry-After` | count / meter with the percentage and text / messages left / nothing / updated / Hebrew right to left / disabled box with the reason and the reset time / the retry time or "tomorrow" (`chat-allowance.test.tsx`, `m6_ac11_*`, `m6_ac12_*`) |
| FE-CHAT-03 | component | Conversational: `generating` with 0 sources; a follow-up with sources then without | the answer renders, no sources panel and no "0 sources", one phase indicator (`chat-allowance.test.tsx`, `m6_fe_chat_03_*`) |
| FE-CHAT-14 | e2e (mocked API) | After the Admin switches to `conversational_admins`: ask, then follow up | the allowance meter instead of the count; the first answer cites, the follow-up has 0 sources and no sources panel (`tests/e2e/chat.mode.mocked.spec.ts`, `pnpm e2e:chat`) |

## Current implementation (LEGACY, not migrated)
- `src/pages/Chat.jsx` with `ChatContext`. It sends the last 20 messages each turn through `fetchChatStreamResponse` in `src/services/api.js`.
- The parser splits each chunk on `\n` without buffering and appends non-JSON data to the answer.
- There is no Stop, citations, conversation list, persistence, department scoping or reset on logout.

## Current implementation (target, M4-05a/05b)
- **Routes and shell:** `/chat` and `/chat/:conversationId` inside `RequireAuth` (`chat-page.tsx`), linked from the dashboard. Everything under the department check is keyed by the active department, so a switch unmounts it: the stream is aborted, the open conversation and the draft are dropped, the address goes back to `/chat` and the list loads again (FE-CHAT-09, SEC-10). A link from the list carries its department in the router state, which is how a stale address is told apart after a switch. A logout or an expired session leaves the protected routes, which unmounts the page the same way, and the query cache is cleared.
- **List** (`conversation-list.tsx`): cursor paging, debounced title search (`q`), rename and delete in accessible dialogs (`admin/modal-dialog.tsx`), all through the typed client in `chat-api.ts` with the generated types.
- **Stream** (`lib/api/sse-fetch.ts`, `chat-stream.ts`): a fetch-based reader for `POST /v1/chat/stream`, beside the `EventSource` helper in `sse.ts` that the Admin status stream keeps. `SseParser` buffers partial lines (also a split CR LF pair and split UTF-8 bytes), emits several events from one chunk, ignores comment lines and drops half an event at the end. `parseChatEvent` validates each event with Zod against the fixed shapes of `docs/contracts/chat-api.md`; invalid data becomes a `malformed` event, ends the stream as `MALFORMED_STREAM` and is never added to the answer. Refusals before the stream opens use the normal envelope: they throw an `ApiError` and go to the global handler, so a 401 follows FE-AUTH-05 (FE-CHAT-08). The CSRF header is added from the in-memory token.
- **Conversation view** (`conversation-view.tsx`, `use-chat-session.ts`, `chat-state.ts`, `composer.tsx`, `message-view.tsx`): Enter sends, Shift+Enter adds a line, blank input cannot be sent, 2,000 characters at most, the box is disabled while streaming and only Stop works. The phase indicator shows `searching` and `generating`; deltas are appended; `done` replaces the text with the stored, citation-cleaned text. Labels such as `[S1]` are hidden while streaming and shown only from the `done` text. An `error` event, a refusal, a network failure or a body that ends with no terminal event marks the message failed with a catalog text (the partial text stays) and frees the input. Stop aborts the fetch, keeps the partial text and labels it "Stopped". The view scrolls to the newest message. A conversation opened from the list is read from the server every time (no cache), so a revoked citation shows as unavailable.
- **Markdown** (`markdown.tsx`): `react-markdown` with `skipHtml` and without images, so raw HTML (a `<script>`) never becomes an element and no remote image is requested. Links open in a new tab with `noopener noreferrer nofollow`, and the library's URL filter rejects `javascript:`. User messages are plain text with whitespace kept.
- **Citations** (`message-view.tsx`): from the validated `done` payload or the history, each shows title and page and links to `/documents/:id?page=N`. A citation that is unavailable, or has no page or document id, is shown as "Source no longer available" with no link, page, title or content. The viewer already opens `?page=N` (FE-DOC-08, `viewer.test.tsx`).
- **Earlier version** (M5-04, M5-AC13, CHAT-15): a saved citation with `earlier_version: true` (and `available: true`) shows as "{title} (from an earlier version)" and links to `/documents/:id` without a page target or quoted text, whatever `page` says. A deleted document stays "Source no longer available". Text in `chat-messages.ts` (English and Hebrew); tests `m5_ac13_*` in `chat-view.test.tsx`.
- **Unavailable state** (FE-CHAT-12): `GET /v1/chat/status` drives a disabled box with an explanation per reason (`ai_disabled`, `admin_only`, `emergency_override`, `global_quota`, `user_quota`, `budget`). The status is read again after every stream, so a refused request shows the real reason. If the status itself cannot be read the box stays usable and the stream route refuses with the real code. History and documents stay usable.
- **Catalogs** (`chat-messages.ts`, English and Hebrew): every screen text and an error text for `CHAT_BUSY`, `CONVERSATION_NOT_FOUND`, `AI_UNAVAILABLE`, `QUOTA_EXCEEDED`, `ACTIVE_DEPARTMENT_REQUIRED`, the in-stream codes (`GENERATION_FAILED`, `ANSWER_TIMEOUT`, `SOURCE_ACCESS_CHANGED`, `RETRIEVAL_FAILED`, `ANSWER_TRUNCATED`) and the client codes `MALFORMED_STREAM` and `STREAM_ENDED`. `error.message` from the API is never shown.
- **Tests:** Vitest in `lib/api/sse-fetch.test.ts`, `features/chat/chat-stream.test.ts`, `chat-list.test.tsx` and `chat-view.test.tsx` (requirement ids in the names); Playwright `tests/e2e/chat.mocked.spec.ts` (`pnpm e2e:chat`) against `tests/e2e/support/chat-fake-api.ts` (ask, stream, cite, Stop, an error event, the disabled state, a revoked citation in history). The e2e stream is a controlled `ReadableStream` behind a fetch wrapper, because `page.route` cannot hold a stream open.

## Current implementation (M6-05, FE-CHAT-14 and FE-CHAT-03)
- **Allowance** (`chat-allowance.tsx`, rendered by `conversation-view.tsx` while chat is available): with `mode: "pipeline"` (or no `mode`) the M4 count stays (`chat-remaining`). With `mode: "conversational"` a native `<meter>` (0 to 100, an accessible name and `aria-valuetext`) and the text "N% of today's chat allowance left"; the messages left are added once fewer than `MESSAGES_LEFT_SHOWN_BELOW` (20) remain, because with a cap of 200 the cost allowance almost always runs out first. A conversational status whose allowance is still `null` shows no count at all (the pipeline count does not apply). The status is read again after every stream, as before.
- **Refusals:** `user_allowance` and `message_cap` keep their catalog text and add "You can chat again from {time}", the next UTC midnight in local time (`allowanceResetTime`). A refusal of the stream that carries `Retry-After` keeps the seconds on the failed message (`retryAfterSeconds` in `chat-state.ts`) and shows "Try again in ..." after the catalog text (`failureText`); a `QUOTA_EXCEEDED` without it says "Please try again tomorrow". `QUOTA_EXCEEDED` now reads "The daily chat limit has been reached", which fits both designs.
- **0 sources:** the parser already accepted `sources: 0` and the view never showed the count; the citations block renders nothing for an answer without citations. Tests now cover it.
- **Text:** `chat-messages.ts` (`allowanceLabel`, `allowanceLeft`, `messagesLeft`, `retryIn`, `availableAgainAt`, `retryTomorrow`), English and Hebrew.

## Known gaps
- Mocked API only: nothing has run against the real backend stream, the Pages proxy or production (M4-AC20). The backend routes were stubs when this was built; they are implemented now, so a local run against the real API is the next check. No Playwright spec runs chat against the real API (the `trial.*` config covers the Admin flows only).
- Playwright is not part of the PR gate (as for the other mocked specs); `pnpm e2e:chat` is run locally and before the milestone PR. The default `playwright.config.ts` ignores `chat.*.spec.ts`, so the deploy smoke is unchanged.
- FE-CHAT-07 is checked by asserting `scrollIntoView` and the phase indicator; real scrolling is not measured in a browser. The view always follows the newest message and does not leave a reader who has scrolled up alone.
- A message that was `streaming` when a conversation was saved (the stale-message case, F15): the backend repairs it as `failed` when the conversation is opened, so the view shows the failed alert with the saved text. No frontend test covers this case.
- Chat is linked only from the dashboard, not yet from the library or the viewer.
- FE-CHAT-14 is tested against the mocked API only; the real allowance values come from M6-04 and the final amounts from M6-07. The reset time assumes the UTC day of the contract; if the API later sends its own retry time in the status, the screen should use it.

## Related docs
`architecture.md`, `my-documents.md`, `../backend/chat.md`, `../cross-cutting/security-and-permissions.md`
