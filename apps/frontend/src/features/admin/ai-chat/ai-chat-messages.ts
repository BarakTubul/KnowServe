import { DEFAULT_LANGUAGE, type Language } from '@/lib/i18n/languages';
import type { AiChatState } from './ai-chat-api';

/** Text of the Admin AI Chat control (FE-ADM-14, PROD-13): English and Hebrew. Errors use the Admin catalog. */
export interface AiChatCatalog {
  title: string;
  intro: string;
  current: string;
  overrideLabel: string;
  overrideOn: string;
  overrideOff: string;
  overrideNote: string;
  loading: string;
  retry: string;
  states: Record<AiChatState, { label: string; description: string }>;
  select: (label: string) => string;
  currentBadge: string;
  saving: string;
  saved: string;
  savedRestrictive: string;
  confirmTitle: string;
  confirmBody: (from: string, to: string) => string;
  confirm: string;
  cancel: string;
}

const en: AiChatCatalog = {
  title: 'AI Chat',
  intro: 'Choose who can ask questions in chat. A change applies to the next request.',
  current: 'Current state',
  overrideLabel: 'Emergency override',
  overrideOn: 'On',
  overrideOff: 'Off',
  overrideNote:
    'The emergency override is on. Chat is off for everyone, whatever state is chosen here.',
  loading: 'Loading the AI Chat state...',
  retry: 'Try again',
  states: {
    disabled: { label: 'Disabled', description: 'Nobody can use chat, including the Admin.' },
    admin_only: { label: 'Admin only', description: 'Only an Admin can use chat.' },
    enabled: { label: 'Enabled', description: 'Every signed-in user can use chat.' },
  },
  select: (label) => `Set AI Chat to ${label}`,
  currentBadge: 'Current',
  saving: 'Saving...',
  saved: 'Saved.',
  savedRestrictive: 'Saved. Answers that are being written will stop within a few seconds.',
  confirmTitle: 'Open chat to more people?',
  confirmBody: (from, to) =>
    `AI Chat moves from "${from}" to "${to}". More people will be able to ask questions, and each question has a cost.`,
  confirm: 'Yes, change it',
  cancel: 'Cancel',
};

const he: AiChatCatalog = {
  title: 'צ׳אט עם בינה מלאכותית',
  intro: 'אפשר לבחור מי רשאי לשאול שאלות בצ׳אט. שינוי חל על הבקשה הבאה.',
  current: 'המצב הנוכחי',
  overrideLabel: 'עקיפת חירום',
  overrideOn: 'פעילה',
  overrideOff: 'כבויה',
  overrideNote: 'עקיפת החירום פעילה. הצ׳אט כבוי לכולם, לא משנה איזה מצב נבחר כאן.',
  loading: 'טוענים את מצב הצ׳אט…',
  retry: 'לנסות שוב',
  states: {
    disabled: { label: 'כבוי', description: 'אף אחד לא יכול להשתמש בצ׳אט, גם לא האדמין.' },
    admin_only: { label: 'לאדמין בלבד', description: 'רק אדמין יכול להשתמש בצ׳אט.' },
    enabled: { label: 'פתוח', description: 'כל משתמש מחובר יכול להשתמש בצ׳אט.' },
  },
  select: (label) => `הגדרת הצ׳אט ל: ${label}`,
  currentBadge: 'נוכחי',
  saving: 'שומרים…',
  saved: 'נשמר.',
  savedRestrictive: 'נשמר. תשובות שנכתבות כרגע ייעצרו בתוך כמה שניות.',
  confirmTitle: 'לפתוח את הצ׳אט ליותר אנשים?',
  confirmBody: (from, to) =>
    `הצ׳אט עובר מ"${from}" ל"${to}". יותר אנשים יוכלו לשאול שאלות, ולכל שאלה יש עלות.`,
  confirm: 'כן, לשנות',
  cancel: 'ביטול',
};

export const AI_CHAT_CATALOGS: Record<Language, AiChatCatalog> = { en, he };

export function aiChatCatalog(language: string = DEFAULT_LANGUAGE): AiChatCatalog {
  return Object.hasOwn(AI_CHAT_CATALOGS, language) ? AI_CHAT_CATALOGS[language as Language] : en;
}
