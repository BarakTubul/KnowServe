import { DEFAULT_LANGUAGE, type Language } from '@/lib/i18n/languages';

/**
 * The grace period of the server (`KS_LIFECYCLE_GRACE_DAYS`, M5 decision 1). It is only used in text
 * before a date is known; wherever the API sends `purge_after` or `rollback_until`, that date is shown.
 */
export const GRACE_DAYS = 7;

/**
 * Text of the M5 lifecycle actions on the Admin screen (FE-ADM-08, FE-ADM-12, rollback, restore):
 * English and Hebrew (PROD-13). Errors use the Admin error catalog.
 */
export interface LifecycleCatalog {
  replaceVersion: string;
  replacementProcessing: string;
  replacementFailed: string;
  rollbackUntil: (date: string) => string;
  restorePrevious: string;
  replace: {
    title: string;
    notice: string;
    fileLabel: string;
    submit: string;
    submitting: string;
    cancel: string;
  };
  rollback: {
    title: string;
    body: (title: string) => string;
    deadline: (date: string) => string;
    confirm: string;
    confirming: string;
    cancel: string;
  };
  remove: {
    title: string;
    body: (title: string) => string;
    restoreWindow: (days: number) => string;
    confirm: string;
    deleting: string;
    cancel: string;
  };
  deleted: {
    title: string;
    intro: (days: number) => string;
    loading: string;
    empty: string;
    retry: string;
    owner: (name: string) => string;
    deletedOn: (date: string) => string;
    removedOn: (date: string) => string;
    restore: string;
    restoreLabel: (title: string) => string;
    restoring: string;
    restored: (title: string) => string;
    loadMore: string;
    loadingMore: string;
  };
}

const en: LifecycleCatalog = {
  replaceVersion: 'Replace version',
  replacementProcessing:
    'A new version is being processed. Users still see the current version until the new one is ready.',
  replacementFailed:
    'The new version could not be processed. Users still see the current version. You can try again or replace it again.',
  rollbackUntil: (date) => `The previous version can be restored until ${date}.`,
  restorePrevious: 'Restore previous version',
  replace: {
    title: 'Replace version',
    notice:
      'The current version stays live for users until the new one is processed successfully. If processing fails, nothing changes for users and you can try again. The document ID, owner and access stay the same.',
    fileLabel: 'New PDF file',
    submit: 'Replace version',
    submitting: 'Replacing...',
    cancel: 'Cancel',
  },
  rollback: {
    title: 'Restore the previous version?',
    body: (title) =>
      `"${title}" goes back to the version that was live before the last replacement. Users, search and chat use it right away. Access does not change.`,
    deadline: (date) => `This is possible until ${date}.`,
    confirm: 'Restore previous version',
    confirming: 'Restoring...',
    cancel: 'Cancel',
  },
  remove: {
    title: 'Delete document',
    body: (title) =>
      `Delete "${title}"? It disappears at once from every department's library, from search and from chat.`,
    restoreWindow: (days) =>
      `You can restore it from "Recently deleted" for ${days} days. After that it is removed for good.`,
    confirm: 'Delete',
    deleting: 'Deleting...',
    cancel: 'Cancel',
  },
  deleted: {
    title: 'Recently deleted',
    intro: (days) =>
      `Deleted documents can be restored for ${days} days. After that they are removed for good.`,
    loading: 'Loading deleted documents...',
    empty: 'No documents were deleted recently.',
    retry: 'Try again',
    owner: (name) => `Owner: ${name}`,
    deletedOn: (date) => `Deleted on ${date}`,
    removedOn: (date) => `Removed for good on ${date}`,
    restore: 'Restore',
    restoreLabel: (title) => `Restore "${title}"`,
    restoring: 'Restoring...',
    restored: (title) => `"${title}" was restored.`,
    loadMore: 'Show more deleted documents',
    loadingMore: 'Loading more...',
  },
};

const he: LifecycleCatalog = {
  replaceVersion: 'החלפת גרסה',
  replacementProcessing:
    'גרסה חדשה נמצאת בעיבוד. המשתמשים עדיין רואים את הגרסה הנוכחית עד שהגרסה החדשה תהיה מוכנה.',
  replacementFailed:
    'לא הצלחנו לעבד את הגרסה החדשה. המשתמשים עדיין רואים את הגרסה הנוכחית. אפשר לנסות שוב או להחליף אותה שוב.',
  rollbackUntil: (date) => `אפשר לשחזר את הגרסה הקודמת עד ${date}.`,
  restorePrevious: 'שחזור הגרסה הקודמת',
  replace: {
    title: 'החלפת גרסה',
    notice:
      'הגרסה הנוכחית נשארת זמינה למשתמשים עד שהגרסה החדשה תעובד בהצלחה. אם העיבוד נכשל, שום דבר לא משתנה עבור המשתמשים ואפשר לנסות שוב. מזהה המסמך, המחלקה שמחזיקה בו וההרשאות נשארים כמו שהם.',
    fileLabel: 'קובץ PDF חדש',
    submit: 'החלפת גרסה',
    submitting: 'מחליפים…',
    cancel: 'ביטול',
  },
  rollback: {
    title: 'לשחזר את הגרסה הקודמת?',
    body: (title) =>
      `"${title}" יחזור לגרסה שהייתה זמינה לפני ההחלפה האחרונה. המשתמשים, החיפוש והצ׳אט ישתמשו בה מיד. ההרשאות לא משתנות.`,
    deadline: (date) => `אפשר לעשות זאת עד ${date}.`,
    confirm: 'שחזור הגרסה הקודמת',
    confirming: 'משחזרים…',
    cancel: 'ביטול',
  },
  remove: {
    title: 'מחיקת מסמך',
    body: (title) =>
      `למחוק את "${title}"? המסמך ייעלם מיד מהספרייה של כל המחלקות, מהחיפוש ומהצ׳אט.`,
    restoreWindow: (days) =>
      `אפשר לשחזר אותו מתוך "נמחקו לאחרונה" במשך ${days} ימים. אחרי זה הוא יוסר לצמיתות.`,
    confirm: 'מחיקה',
    deleting: 'מוחקים…',
    cancel: 'ביטול',
  },
  deleted: {
    title: 'נמחקו לאחרונה',
    intro: (days) => `אפשר לשחזר מסמכים שנמחקו במשך ${days} ימים. אחרי זה הם יוסרו לצמיתות.`,
    loading: 'טוענים מסמכים שנמחקו…',
    empty: 'לא נמחקו מסמכים לאחרונה.',
    retry: 'לנסות שוב',
    owner: (name) => `המחלקה שמחזיקה במסמך: ${name}`,
    deletedOn: (date) => `נמחק ב-${date}`,
    removedOn: (date) => `יוסר לצמיתות ב-${date}`,
    restore: 'שחזור',
    restoreLabel: (title) => `שחזור "${title}"`,
    restoring: 'משחזרים…',
    restored: (title) => `"${title}" שוחזר.`,
    loadMore: 'הצגת מסמכים נוספים שנמחקו',
    loadingMore: 'טוענים עוד…',
  },
};

export const LIFECYCLE_CATALOGS: Record<Language, LifecycleCatalog> = { en, he };

export function lifecycleCatalog(language: Language = DEFAULT_LANGUAGE): LifecycleCatalog {
  return LIFECYCLE_CATALOGS[language];
}

/** A calendar date in the interface language, for lists. */
export function formatDay(iso: string, language: Language = DEFAULT_LANGUAGE): string {
  return new Intl.DateTimeFormat(language, { dateStyle: 'medium' }).format(new Date(iso));
}

/** A date and time in the interface language, for a deadline such as `rollback_until`. */
export function formatDeadline(iso: string, language: Language = DEFAULT_LANGUAGE): string {
  return new Intl.DateTimeFormat(language, { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(iso),
  );
}
