import { DEFAULT_LANGUAGE, type Language } from '@/lib/i18n/languages';
import type { AiChatMode, AiChatState } from './ai-chat-api';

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
  /** The chat mode (M6-AC13): how chat answers, beside the state that says who may chat. */
  mode: {
    title: string;
    intro: string;
    current: string;
    updatedAt: string;
    neverChanged: string;
    modes: Record<AiChatMode, { label: string; description: string }>;
    select: (label: string) => string;
    saved: string;
    confirmTitle: string;
    confirmBody: (from: string, to: string) => string;
    confirm: string;
  };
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
  mode: {
    title: 'Chat mode',
    intro: 'Choose how chat answers. The state above still decides who may chat.',
    current: 'Current mode',
    updatedAt: 'Last changed',
    neverChanged: 'Not changed yet',
    modes: {
      pipeline: {
        label: 'Search every question',
        description:
          'Every question searches the documents first and is answered from what is found. The tested design.',
      },
      conversational_admins: {
        label: 'Conversational, Admins only',
        description:
          'Admins get the conversational assistant, which searches only when needed and can follow up on earlier answers. Everyone else keeps the search-every-question design.',
      },
      conversational_all: {
        label: 'Conversational, everyone',
        description:
          'Everyone who may chat gets the conversational assistant, with a daily chat allowance per person.',
      },
    },
    select: (label) => `Set the chat mode to ${label}`,
    saved: 'Saved. The new mode applies from the next message.',
    confirmTitle: 'Change the chat mode?',
    confirmBody: (from, to) =>
      `The chat mode moves from "${from}" to "${to}". The change applies from the next message; answers already being written finish in the old mode.`,
    confirm: 'Yes, change the mode',
  },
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
  mode: {
    title: 'אופן הצ׳אט',
    intro: 'אפשר לבחור איך הצ׳אט עונה. המצב שלמעלה עדיין קובע מי רשאי להשתמש בצ׳אט.',
    current: 'האופן הנוכחי',
    updatedAt: 'שונה לאחרונה',
    neverChanged: 'עדיין לא שונה',
    modes: {
      pipeline: {
        label: 'חיפוש בכל שאלה',
        description: 'כל שאלה מחפשת קודם במסמכים ונענית לפי מה שנמצא. זה האופן שנבדק.',
      },
      conversational_admins: {
        label: 'שיחתי, לאדמינים בלבד',
        description:
          'אדמינים מקבלים את העוזר השיחתי, שמחפש רק כשצריך ויכול להמשיך תשובות קודמות. כל השאר נשארים עם חיפוש בכל שאלה.',
      },
      conversational_all: {
        label: 'שיחתי, לכולם',
        description: 'כל מי שרשאי להשתמש בצ׳אט מקבל את העוזר השיחתי, עם מכסת צ׳אט יומית לכל אחד.',
      },
    },
    select: (label) => `הגדרת אופן הצ׳אט ל: ${label}`,
    saved: 'נשמר. האופן החדש חל מההודעה הבאה.',
    confirmTitle: 'לשנות את אופן הצ׳אט?',
    confirmBody: (from, to) =>
      `אופן הצ׳אט עובר מ"${from}" ל"${to}". השינוי חל מההודעה הבאה; תשובות שנכתבות כרגע יסתיימו באופן הקודם.`,
    confirm: 'כן, לשנות את האופן',
  },
};

export const AI_CHAT_CATALOGS: Record<Language, AiChatCatalog> = { en, he };

export function aiChatCatalog(language: string = DEFAULT_LANGUAGE): AiChatCatalog {
  return Object.hasOwn(AI_CHAT_CATALOGS, language) ? AI_CHAT_CATALOGS[language as Language] : en;
}
