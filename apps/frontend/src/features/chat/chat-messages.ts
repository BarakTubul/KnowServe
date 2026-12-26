import { ApiError } from '@/lib/api/errors';
import { DEFAULT_LANGUAGE, messageForCode, type Language } from '@/lib/i18n/languages';
import type { ChatStatusReason } from './chat-api';

/**
 * Chat message catalogs (PROD-13, FE-ARCH-14, OPEN-29): one per language. Error text is keyed by the
 * stable code (an HTTP error code, an in-stream error code or a code the client invents) with a
 * generic fallback. `error.message` from the API is never shown.
 */
export interface ChatCatalog {
  title: string;
  backToDashboard: string;
  changeDepartment: string;
  newChat: string;
  conversationsHeading: string;
  searchLabel: string;
  searchPlaceholder: string;
  loadingList: string;
  emptyList: string;
  noMatch: string;
  loadMore: string;
  loadingMore: string;
  retry: string;
  rename: string;
  renameLabel: string;
  save: string;
  saving: string;
  cancel: string;
  remove: string;
  deleteTitle: string;
  deleteBody: (title: string) => string;
  deleting: string;
  untitled: string;
  loadingConversation: string;
  emptyConversation: string;
  composerLabel: string;
  composerPlaceholder: string;
  composerHint: string;
  send: string;
  stop: string;
  you: string;
  assistant: string;
  phaseSearching: string;
  phaseGenerating: string;
  stopped: string;
  failed: string;
  sources: string;
  sourcePage: (title: string, page: number) => string;
  sourceUnavailable: string;
  sourceEarlierVersion: (title: string) => string;
  remaining: (remaining: number, limit: number) => string;
  /** Conversational design (M6-AC12): the accessible name of the allowance meter. */
  allowanceLabel: string;
  allowanceLeft: (percent: number) => string;
  messagesLeft: (count: number) => string;
  /** A refusal that came with a Retry-After value in seconds. */
  retryIn: (seconds: number) => string;
  /** The conversational limits reset at the start of the next UTC day; `time` is local. */
  availableAgainAt: (time: string) => string;
  /** After a daily-limit refusal that came without a retry time. */
  retryTomorrow: string;
  unavailableTitle: string;
  unavailable: Record<ChatStatusReason, string>;
  errors: Record<string, string> & { generic: string };
}

const en: ChatCatalog = {
  title: 'Ask your documents',
  backToDashboard: 'Back to dashboard',
  changeDepartment: 'Change department',
  newChat: 'New chat',
  conversationsHeading: 'Conversations',
  searchLabel: 'Search conversations',
  searchPlaceholder: 'Search by title',
  loadingList: 'Loading conversations...',
  emptyList: 'No conversations yet in this department.',
  noMatch: 'No conversations match your search.',
  loadMore: 'Load more',
  loadingMore: 'Loading...',
  retry: 'Try again',
  rename: 'Rename',
  renameLabel: 'Conversation title',
  save: 'Save',
  saving: 'Saving...',
  cancel: 'Cancel',
  remove: 'Delete',
  deleteTitle: 'Delete conversation',
  deleteBody: (title) => `Delete "${title}" and its messages? This cannot be undone.`,
  deleting: 'Deleting...',
  untitled: 'Untitled conversation',
  loadingConversation: 'Loading the conversation...',
  emptyConversation: 'Ask a question about the documents in your active department.',
  composerLabel: 'Your question',
  composerPlaceholder: 'Ask a question about your documents',
  composerHint: 'Enter sends, Shift+Enter adds a new line.',
  send: 'Send',
  stop: 'Stop',
  you: 'You',
  assistant: 'Assistant',
  phaseSearching: 'Searching the documents...',
  phaseGenerating: 'Writing the answer...',
  stopped: 'Stopped',
  failed: 'The answer could not be completed.',
  sources: 'Sources',
  sourcePage: (title, page) => `${title}, page ${page}`,
  sourceUnavailable: 'Source no longer available',
  sourceEarlierVersion: (title) => `${title} (from an earlier version)`,
  remaining: (remaining, limit) => `${remaining} of ${limit} questions left today`,
  allowanceLabel: "Today's chat allowance",
  allowanceLeft: (percent) => `${percent}% of today's chat allowance left`,
  messagesLeft: (count) => (count === 1 ? '1 message left today' : `${count} messages left today`),
  retryIn: (seconds) => {
    if (seconds < 60) return `Try again in ${Math.max(seconds, 1)} seconds.`;
    const minutes = Math.ceil(seconds / 60);
    if (minutes < 60)
      return minutes === 1 ? 'Try again in 1 minute.' : `Try again in ${minutes} minutes.`;
    const hours = Math.ceil(minutes / 60);
    return hours === 1 ? 'Try again in 1 hour.' : `Try again in ${hours} hours.`;
  },
  availableAgainAt: (time) => `You can chat again from ${time}.`,
  retryTomorrow: 'Please try again tomorrow.',
  unavailableTitle: 'Chat is not available right now',
  unavailable: {
    ok: '',
    ai_disabled:
      'AI chat is switched off for now. You can still browse your documents and read your earlier conversations.',
    admin_only:
      'AI chat is not open to your account yet. You can still browse your documents and read your earlier conversations.',
    emergency_override:
      'AI chat is paused for maintenance. You can still browse your documents and read your earlier conversations.',
    global_quota:
      'AI chat has reached its limit for today. Please try again tomorrow. Your documents and earlier conversations stay available.',
    user_quota:
      'You have used all your questions for today. Please try again tomorrow. Your documents and earlier conversations stay available.',
    budget:
      'AI chat has reached its daily budget. Please try again tomorrow. Your documents and earlier conversations stay available.',
    user_allowance:
      'You have used your chat allowance for today. Please try again tomorrow. Your documents and earlier conversations stay available.',
    message_cap:
      'You have sent the most messages allowed for today. Please try again tomorrow. Your documents and earlier conversations stay available.',
  },
  errors: {
    generic: 'Something went wrong. Please try again.',
    NETWORK_ERROR: 'We could not reach the server. Check your connection and try again.',
    UNAUTHENTICATED: 'Your session has ended. Please sign in again.',
    ACTIVE_DEPARTMENT_REQUIRED: 'Choose a department before asking a question.',
    VALIDATION_ERROR: 'That input could not be used. Check it and try again.',
    RATE_LIMITED: 'Too many requests right now. Please wait a moment and try again.',
    CHAT_BUSY: 'Another answer is still being written. Wait for it to finish, then ask again.',
    CONVERSATION_NOT_FOUND: 'This conversation was not found. It may have been deleted.',
    AI_UNAVAILABLE: 'AI chat is not available right now. You can still browse your documents.',
    QUOTA_EXCEEDED: 'The daily chat limit has been reached.',
    DEPENDENCY_UNAVAILABLE: 'The service is temporarily unavailable. Please try again soon.',
    GENERATION_FAILED: 'The answer could not be completed. Please ask again.',
    ANSWER_TIMEOUT: 'The answer took too long. Please ask again.',
    ANSWER_TRUNCATED:
      'This answer is incomplete: it reached the length limit. Ask for a shorter answer, or ask about one part at a time.',
    SOURCE_ACCESS_CHANGED:
      'Your access to one of the sources changed, so the answer was stopped. Ask again to use the documents you can read now.',
    RETRIEVAL_FAILED: 'The documents could not be searched just now. Please ask again.',
    MALFORMED_STREAM: 'The answer arrived in a form we could not read. Please ask again.',
    STREAM_ENDED: 'The connection was lost before the answer was complete. Please ask again.',
  },
};

const he: ChatCatalog = {
  title: 'שאלות על המסמכים',
  backToDashboard: 'חזרה ללוח הבקרה',
  changeDepartment: 'החלפת מחלקה',
  newChat: 'שיחה חדשה',
  conversationsHeading: 'שיחות',
  searchLabel: 'חיפוש שיחות',
  searchPlaceholder: 'חיפוש לפי כותרת',
  loadingList: 'טוענים שיחות…',
  emptyList: 'עדיין אין שיחות במחלקה הזו.',
  noMatch: 'לא נמצאו שיחות שמתאימות לחיפוש.',
  loadMore: 'להציג עוד',
  loadingMore: 'טוענים…',
  retry: 'לנסות שוב',
  rename: 'שינוי שם',
  renameLabel: 'כותרת השיחה',
  save: 'שמירה',
  saving: 'שומרים…',
  cancel: 'ביטול',
  remove: 'מחיקה',
  deleteTitle: 'מחיקת שיחה',
  deleteBody: (title) => `למחוק את "${title}" ואת ההודעות שבה? אי אפשר לבטל את המחיקה.`,
  deleting: 'מוחקים…',
  untitled: 'שיחה ללא כותרת',
  loadingConversation: 'טוענים את השיחה…',
  emptyConversation: 'אפשר לשאול שאלה על המסמכים של המחלקה הפעילה.',
  composerLabel: 'השאלה שלכם',
  composerPlaceholder: 'שאלו שאלה על המסמכים',
  composerHint: 'Enter שולח, Shift+Enter מוסיף שורה חדשה.',
  send: 'שליחה',
  stop: 'עצירה',
  you: 'אתם',
  assistant: 'העוזר',
  phaseSearching: 'מחפשים במסמכים…',
  phaseGenerating: 'כותבים את התשובה…',
  stopped: 'נעצר',
  failed: 'לא הצלחנו להשלים את התשובה.',
  sources: 'מקורות',
  sourcePage: (title, page) => `${title}, עמוד ${page}`,
  sourceUnavailable: 'המקור כבר אינו זמין',
  sourceEarlierVersion: (title) => `${title} (מגרסה קודמת)`,
  remaining: (remaining, limit) => `נותרו ${remaining} מתוך ${limit} שאלות להיום`,
  allowanceLabel: 'מכסת הצ׳אט של היום',
  allowanceLeft: (percent) => `נותרו ${percent}% ממכסת הצ׳אט של היום`,
  messagesLeft: (count) => (count === 1 ? 'נותרה הודעה אחת להיום' : `נותרו ${count} הודעות להיום`),
  retryIn: (seconds) => {
    if (seconds < 60) return `אפשר לנסות שוב בעוד ${Math.max(seconds, 1)} שניות.`;
    const minutes = Math.ceil(seconds / 60);
    if (minutes < 60)
      return minutes === 1 ? 'אפשר לנסות שוב בעוד דקה.' : `אפשר לנסות שוב בעוד ${minutes} דקות.`;
    const hours = Math.ceil(minutes / 60);
    return hours === 1 ? 'אפשר לנסות שוב בעוד שעה.' : `אפשר לנסות שוב בעוד ${hours} שעות.`;
  },
  availableAgainAt: (time) => `אפשר לחזור לצ׳אט החל מ־${time}.`,
  retryTomorrow: 'אפשר לנסות שוב מחר.',
  unavailableTitle: 'הצ׳אט אינו זמין כרגע',
  unavailable: {
    ok: '',
    ai_disabled:
      'הצ׳אט עם הבינה המלאכותית כבוי כרגע. עדיין אפשר לעיין במסמכים ולקרוא שיחות קודמות.',
    admin_only:
      'הצ׳אט עם הבינה המלאכותית עדיין לא פתוח לחשבון שלכם. עדיין אפשר לעיין במסמכים ולקרוא שיחות קודמות.',
    emergency_override:
      'הצ׳אט עם הבינה המלאכותית מושהה לצורכי תחזוקה. עדיין אפשר לעיין במסמכים ולקרוא שיחות קודמות.',
    global_quota:
      'הצ׳אט הגיע למגבלה של היום. אפשר לנסות שוב מחר. המסמכים והשיחות הקודמות נשארים זמינים.',
    user_quota:
      'השתמשתם בכל השאלות של היום. אפשר לנסות שוב מחר. המסמכים והשיחות הקודמות נשארים זמינים.',
    budget: 'הצ׳אט הגיע לתקציב היומי. אפשר לנסות שוב מחר. המסמכים והשיחות הקודמות נשארים זמינים.',
    user_allowance:
      'ניצלתם את מכסת הצ׳אט של היום. אפשר לנסות שוב מחר. המסמכים והשיחות הקודמות נשארים זמינים.',
    message_cap:
      'שלחתם את מספר ההודעות המרבי להיום. אפשר לנסות שוב מחר. המסמכים והשיחות הקודמות נשארים זמינים.',
  },
  errors: {
    generic: 'משהו השתבש. כדאי לנסות שוב.',
    NETWORK_ERROR: 'לא הצלחנו להתחבר לשרת. כדאי לבדוק את החיבור לאינטרנט ולנסות שוב.',
    UNAUTHENTICATED: 'החיבור שלכם הסתיים. יש להתחבר שוב.',
    ACTIVE_DEPARTMENT_REQUIRED: 'יש לבחור מחלקה לפני ששואלים שאלה.',
    VALIDATION_ERROR: 'אי אפשר להשתמש בקלט הזה. כדאי לבדוק אותו ולנסות שוב.',
    RATE_LIMITED: 'יש כרגע יותר מדי בקשות. אפשר להמתין רגע ולנסות שוב.',
    CHAT_BUSY: 'תשובה אחרת עדיין נכתבת. אפשר להמתין שתסתיים ואז לשאול שוב.',
    CONVERSATION_NOT_FOUND: 'השיחה לא נמצאה. ייתכן שהיא נמחקה.',
    AI_UNAVAILABLE: 'הצ׳אט עם הבינה המלאכותית אינו זמין כרגע. עדיין אפשר לעיין במסמכים.',
    QUOTA_EXCEEDED: 'הגעתם למגבלת הצ׳אט היומית.',
    DEPENDENCY_UNAVAILABLE: 'השירות אינו זמין כרגע. אפשר לנסות שוב בעוד זמן קצר.',
    GENERATION_FAILED: 'לא הצלחנו להשלים את התשובה. אפשר לשאול שוב.',
    ANSWER_TIMEOUT: 'התשובה לקחה יותר מדי זמן. אפשר לשאול שוב.',
    ANSWER_TRUNCATED:
      'התשובה אינה שלמה: היא הגיעה למגבלת האורך. אפשר לבקש תשובה קצרה יותר, או לשאול על חלק אחד בכל פעם.',
    SOURCE_ACCESS_CHANGED:
      'ההרשאה שלכם לאחד המקורות השתנתה, ולכן התשובה נעצרה. אפשר לשאול שוב ולהשתמש במסמכים שמותר לכם לקרוא עכשיו.',
    RETRIEVAL_FAILED: 'לא הצלחנו לחפש במסמכים כרגע. אפשר לשאול שוב.',
    MALFORMED_STREAM: 'התשובה הגיעה בצורה שלא הצלחנו לקרוא. אפשר לשאול שוב.',
    STREAM_ENDED: 'החיבור נותק לפני שהתשובה הושלמה. אפשר לשאול שוב.',
  },
};

export const CHAT_CATALOGS: Record<Language, ChatCatalog> = { en, he };

export function chatCatalog(language: string = DEFAULT_LANGUAGE): ChatCatalog {
  return Object.hasOwn(CHAT_CATALOGS, language) ? CHAT_CATALOGS[language as Language] : en;
}

/** Text for a code (HTTP, in-stream or client side). Unknown codes get the generic message. */
export function chatErrorText(code: string, catalog: ChatCatalog = en): string {
  return messageForCode(catalog.errors, en.errors, code);
}

/** Friendly text for a failed call: by code, never `error.message` (FE-ARCH-14). */
export function chatErrorMessage(error: unknown, catalog: ChatCatalog = en): string {
  if (error instanceof ApiError) {
    let code = error.code;
    if (code === 'UNEXPECTED_RESPONSE') {
      if (error.status === 503) code = 'DEPENDENCY_UNAVAILABLE';
      else if (error.status === 429) code = 'RATE_LIMITED';
    }
    return chatErrorText(code, catalog);
  }
  return catalog.errors.generic;
}

/**
 * The failure text of an answer: the catalog text for its code, then the retry time when the refusal
 * carried a Retry-After value (M6-AC11, M6-AC12). A daily-limit refusal without one says "tomorrow".
 */
export function failureText(
  code: string,
  retryAfterSeconds: number | null,
  catalog: ChatCatalog = en,
): string {
  const base = chatErrorText(code, catalog);
  if (retryAfterSeconds !== null) return `${base} ${catalog.retryIn(retryAfterSeconds)}`;
  if (code === 'QUOTA_EXCEEDED') return `${base} ${catalog.retryTomorrow}`;
  return base;
}

/**
 * The start of the next UTC day, when the conversational allowance and message cap reset (M6 decision
 * 9: per user and UTC day), as a local time in the reader's language.
 */
export function allowanceResetTime(language: string, now: Date = new Date()): string {
  const reset = new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1, 0, 0, 0),
  );
  return new Intl.DateTimeFormat(language === 'he' ? 'he-IL' : 'en-GB', {
    weekday: 'long',
    hour: '2-digit',
    minute: '2-digit',
  }).format(reset);
}
