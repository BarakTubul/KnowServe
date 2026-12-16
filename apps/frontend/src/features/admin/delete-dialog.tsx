import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { useAuth } from '@/features/auth/auth-context';
import { useLanguage } from '@/lib/i18n/language-context';
import { deleteAdminDocument, type AdminDocument } from './admin-api';
import { refreshAfterLifecycleChange } from './admin-cache';
import { describeAdminError } from './admin-error-messages';
import { GRACE_DAYS, lifecycleCatalog } from './lifecycle-messages';
import { ModalDialog } from './modal-dialog';

/**
 * Soft-delete confirmation (FE-ADM-08): an accessible dialog that states the restore window; cancel
 * does nothing. A deleted document has no `purge_after` yet, so the window is the grace period in days;
 * the exact removal date then appears in "Recently deleted".
 */
export function DeleteDialog({
  document,
  onClose,
}: {
  document: AdminDocument;
  onClose: () => void;
}) {
  const { identity } = useAuth();
  const { language } = useLanguage();
  const text = lifecycleCatalog(language).remove;
  const queryClient = useQueryClient();
  const remove = useMutation({
    mutationFn: () => deleteAdminDocument(document.document_id),
    onSuccess: async () => {
      await refreshAfterLifecycleChange(queryClient, identity);
      onClose();
    },
  });
  return (
    <ModalDialog
      title={text.title}
      onClose={onClose}
      busy={remove.isPending}
      testId="delete-dialog"
    >
      <p className="text-sm" dir="auto">
        {text.body(document.title)}
      </p>
      <p className="text-sm" data-testid="delete-restore-window">
        {text.restoreWindow(GRACE_DAYS)}
      </p>
      {remove.isError && (
        <Alert variant="error">{describeAdminError(remove.error, language)}</Alert>
      )}
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={onClose} disabled={remove.isPending}>
          {text.cancel}
        </Button>
        <Button variant="destructive" onClick={() => remove.mutate()} disabled={remove.isPending}>
          {remove.isPending ? text.deleting : text.confirm}
        </Button>
      </div>
    </ModalDialog>
  );
}
