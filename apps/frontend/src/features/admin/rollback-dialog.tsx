import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { useAuth } from '@/features/auth/auth-context';
import { ApiError } from '@/lib/api/errors';
import { useLanguage } from '@/lib/i18n/language-context';
import { rollbackAdminDocument, type AdminDocument, type PreviousRevision } from './admin-api';
import { patchAdminDocument, refreshAdminDocuments } from './admin-cache';
import { describeAdminError } from './admin-error-messages';
import { formatDeadline, lifecycleCatalog } from './lifecycle-messages';
import { ModalDialog } from './modal-dialog';

/**
 * Confirmation for "Restore previous version" (M5-02, ADM-15). Opened only where the server says
 * `can_rollback`. The request names the revision shown here, so a stale screen cannot flip the
 * document to another one; the server answers `ROLLBACK_NOT_AVAILABLE` then, and the list is refetched.
 */
export function RollbackDialog({
  document,
  previous,
  onClose,
}: {
  document: AdminDocument;
  previous: PreviousRevision;
  onClose: () => void;
}) {
  const { identity } = useAuth();
  const { language } = useLanguage();
  const text = lifecycleCatalog(language).rollback;
  const queryClient = useQueryClient();
  const rollback = useMutation({
    mutationFn: () => rollbackAdminDocument(document.document_id, previous.revision_id),
    onSuccess: async (updated) => {
      patchAdminDocument(queryClient, identity, updated);
      await refreshAdminDocuments(queryClient, identity);
      onClose();
    },
    onError: (error) => {
      // A conflict or a missing document means the screen is stale: show the truth behind the dialog.
      if (error instanceof ApiError && (error.status === 409 || error.status === 404)) {
        void refreshAdminDocuments(queryClient, identity);
      }
    },
  });
  return (
    <ModalDialog
      title={text.title}
      onClose={onClose}
      busy={rollback.isPending}
      testId="rollback-dialog"
    >
      <p className="text-sm" dir="auto">
        {text.body(document.title)}
      </p>
      <p className="text-sm" data-testid="rollback-deadline">
        {text.deadline(formatDeadline(previous.rollback_until, language))}
      </p>
      {rollback.isError && (
        <Alert variant="error" data-testid="rollback-error">
          {describeAdminError(rollback.error, language)}
        </Alert>
      )}
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={onClose} disabled={rollback.isPending}>
          {text.cancel}
        </Button>
        <Button onClick={() => rollback.mutate()} disabled={rollback.isPending}>
          {rollback.isPending ? text.confirming : text.confirm}
        </Button>
      </div>
    </ModalDialog>
  );
}
