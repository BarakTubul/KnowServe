import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { useAuth } from '@/features/auth/auth-context';
import { useLanguage } from '@/lib/i18n/language-context';
import { listDeletedDocuments, restoreAdminDocument, type DeletedDocument } from './admin-api';
import { deletedDocumentsKey, refreshAfterLifecycleChange } from './admin-cache';
import { describeAdminError } from './admin-error-messages';
import { GRACE_DAYS, formatDay, lifecycleCatalog } from './lifecycle-messages';

function DeletedRow({
  document,
  onRestored,
  onFailed,
}: {
  document: DeletedDocument;
  onRestored: (title: string) => void;
  onFailed: (message: string) => void;
}) {
  const { identity } = useAuth();
  const { language } = useLanguage();
  const text = lifecycleCatalog(language).deleted;
  const queryClient = useQueryClient();
  const restore = useMutation({
    mutationFn: () => restoreAdminDocument(document.document_id),
    onSuccess: async () => {
      onRestored(document.title);
      await refreshAfterLifecycleChange(queryClient, identity);
    },
    // Restored elsewhere or removed by the sweep: the list shows the truth again. The message is
    // shown by the section, because the refetch can remove this row (M5-07 review).
    onError: (error) => {
      onFailed(describeAdminError(error, language));
      void refreshAfterLifecycleChange(queryClient, identity);
    },
  });
  return (
    <li
      data-testid="deleted-document"
      data-document-id={document.document_id}
      className="flex flex-col gap-1 rounded-md border border-border p-3"
    >
      <span className="font-medium" dir="auto">
        {document.title}
      </span>
      <bdi className="text-sm text-muted-foreground">{document.filename}</bdi>
      <p className="text-sm text-muted-foreground">
        {text.owner(document.owner_department.name)} ·{' '}
        {text.deletedOn(formatDay(document.deleted_at, language))}
      </p>
      <p className="text-sm" data-testid="deleted-removed-on">
        {text.removedOn(formatDay(document.purge_after, language))}
      </p>
      <div>
        <Button
          size="sm"
          variant="outline"
          aria-label={text.restoreLabel(document.title)}
          disabled={restore.isPending}
          onClick={() => restore.mutate()}
        >
          {restore.isPending ? text.restoring : text.restore}
        </Button>
      </div>
    </li>
  );
}

/**
 * "Recently deleted" (FE-ADM-08, M5-03): documents deleted within the grace period, with the date they
 * are removed for good and a Restore action. A restore refetches this list and the document list.
 * Pages of 100 follow the server's cursor with a "show more" button, as the document list does
 * (M6-AC21).
 */
export function RecentlyDeleted() {
  const { identity } = useAuth();
  const { language } = useLanguage();
  const text = lifecycleCatalog(language).deleted;
  const [restored, setRestored] = useState<string | null>(null);
  const [restoreError, setRestoreError] = useState<string | null>(null);
  const deleted = useInfiniteQuery({
    queryKey: deletedDocumentsKey(identity),
    queryFn: ({ pageParam }) => listDeletedDocuments(pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => (last.has_more && last.next_cursor ? last.next_cursor : undefined),
    enabled: identity !== null,
  });
  const items = deleted.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <section
      aria-labelledby="recently-deleted-title"
      data-testid="recently-deleted"
      className="flex flex-col gap-2"
    >
      <h2 id="recently-deleted-title" className="text-lg font-semibold">
        {text.title}
      </h2>
      <p className="text-sm text-muted-foreground">{text.intro(GRACE_DAYS)}</p>
      {restored && (
        <Alert variant="success" data-testid="restored-notice">
          {text.restored(restored)}
        </Alert>
      )}
      {restoreError && (
        <Alert variant="error" data-testid="restore-error">
          {restoreError}
        </Alert>
      )}
      {deleted.isPending && <p role="status">{text.loading}</p>}
      {deleted.isError && (
        <Alert variant="error" data-testid="deleted-list-error">
          {describeAdminError(deleted.error, language)}{' '}
          <button type="button" className="underline" onClick={() => void deleted.refetch()}>
            {text.retry}
          </button>
        </Alert>
      )}
      {deleted.isSuccess && items.length === 0 && (
        <p data-testid="deleted-empty" className="text-sm">
          {text.empty}
        </p>
      )}
      {items.length > 0 && (
        <ul className="flex flex-col gap-2">
          {items.map((item) => (
            <DeletedRow
              key={item.document_id}
              document={item}
              onRestored={(title) => {
                setRestoreError(null);
                setRestored(title);
              }}
              onFailed={(message) => {
                setRestored(null);
                setRestoreError(message);
              }}
            />
          ))}
        </ul>
      )}
      {deleted.hasNextPage && (
        <Button
          variant="outline"
          className="self-start"
          data-testid="deleted-load-more"
          disabled={deleted.isFetchingNextPage}
          onClick={() => void deleted.fetchNextPage()}
        >
          {deleted.isFetchingNextPage ? text.loadingMore : text.loadMore}
        </Button>
      )}
    </section>
  );
}
