import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQueryClient,
} from '@tanstack/react-query';
import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ModalDialog } from '@/features/admin/modal-dialog';
import { departmentKey, useAuth } from '@/features/auth/auth-context';
import { useLanguage } from '@/lib/i18n/language-context';
import {
  deleteConversation,
  listConversations,
  renameConversation,
  type Conversation,
} from './chat-api';
import { chatCatalog, chatErrorMessage } from './chat-messages';
import { conversationsKey } from './conversation-view';

const SEARCH_DEBOUNCE_MS = 250;
const TITLE_MAX = 120;

function useDebounced(value: string, delayMs: number): string {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}

interface ListProps {
  activeId: string | undefined;
  /** The department the links belong to, so a department switch can tell a stale address (FE-CHAT-09). */
  departmentId: string;
  onDeleted: (id: string) => void;
}

/** Conversations of the active department: title search, rename and delete (FE-CHAT-01). */
export function ConversationList({ activeId, departmentId, onDeleted }: ListProps) {
  const { identity } = useAuth();
  const { language } = useLanguage();
  const text = chatCatalog(language);
  const queryClient = useQueryClient();
  const [search, setSearch] = useState('');
  const [renaming, setRenaming] = useState<Conversation | null>(null);
  const [deleting, setDeleting] = useState<Conversation | null>(null);
  const q = useDebounced(search.trim(), SEARCH_DEBOUNCE_MS);

  const list = useInfiniteQuery({
    queryKey: [...conversationsKey(identity), { q }],
    queryFn: ({ pageParam }) => listConversations({ q, cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => (last.has_more && last.next_cursor ? last.next_cursor : undefined),
    placeholderData: keepPreviousData,
    enabled: identity?.active_department != null,
  });
  const items = list.data?.pages.flatMap((page) => page.items) ?? [];

  function refresh() {
    void queryClient.invalidateQueries({ queryKey: departmentKey(identity, 'conversations') });
  }

  return (
    <nav
      aria-label={text.conversationsHeading}
      data-testid="chat-list"
      className="flex flex-col gap-3"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">{text.conversationsHeading}</h2>
        <Button asChild variant="outline" size="sm">
          <Link to="/chat" data-testid="chat-new">
            {text.newChat}
          </Link>
        </Button>
      </div>
      <label className="flex flex-col gap-1 text-sm">
        {text.searchLabel}
        <Input
          type="search"
          value={search}
          placeholder={text.searchPlaceholder}
          onChange={(event) => setSearch(event.target.value)}
        />
      </label>
      {list.isPending && <p role="status">{text.loadingList}</p>}
      {list.isError && (
        <Alert variant="error" data-testid="chat-list-error">
          {chatErrorMessage(list.error, text)}{' '}
          <button type="button" className="underline" onClick={() => void list.refetch()}>
            {text.retry}
          </button>
        </Alert>
      )}
      {list.isSuccess && items.length === 0 && (
        <p data-testid={q ? 'chat-list-no-match' : 'chat-list-empty'} className="text-sm">
          {q ? text.noMatch : text.emptyList}
        </p>
      )}
      {items.length > 0 && (
        <ul className="flex flex-col gap-1">
          {items.map((item) => (
            <li
              key={item.id}
              data-testid="chat-list-item"
              className="flex items-center justify-between gap-2 rounded-md border border-border px-2 py-1"
            >
              <Link
                to={`/chat/${encodeURIComponent(item.id)}`}
                state={{ department: departmentId }}
                aria-current={item.id === activeId ? 'page' : undefined}
                className={`min-w-0 flex-1 truncate text-sm ${item.id === activeId ? 'font-semibold' : ''}`}
              >
                {item.title || text.untitled}
              </Link>
              <button
                type="button"
                className="text-xs underline"
                aria-label={`${text.rename}: ${item.title}`}
                onClick={() => setRenaming(item)}
              >
                {text.rename}
              </button>
              <button
                type="button"
                className="text-xs underline"
                aria-label={`${text.remove}: ${item.title}`}
                onClick={() => setDeleting(item)}
              >
                {text.remove}
              </button>
            </li>
          ))}
        </ul>
      )}
      {list.hasNextPage && (
        <Button
          variant="outline"
          size="sm"
          className="self-start"
          disabled={list.isFetchingNextPage}
          onClick={() => void list.fetchNextPage()}
        >
          {list.isFetchingNextPage ? text.loadingMore : text.loadMore}
        </Button>
      )}
      {renaming && (
        <RenameDialog
          conversation={renaming}
          onClose={() => setRenaming(null)}
          onSaved={() => {
            setRenaming(null);
            refresh();
          }}
        />
      )}
      {deleting && (
        <DeleteDialog
          conversation={deleting}
          onClose={() => setDeleting(null)}
          onDeleted={(id) => {
            setDeleting(null);
            refresh();
            onDeleted(id);
          }}
        />
      )}
    </nav>
  );
}

function RenameDialog({
  conversation,
  onClose,
  onSaved,
}: {
  conversation: Conversation;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { language } = useLanguage();
  const text = chatCatalog(language);
  const [title, setTitle] = useState(conversation.title);
  const rename = useMutation({
    mutationFn: (next: string) => renameConversation(conversation.id, next),
    onSuccess: onSaved,
  });
  const trimmed = title.trim();
  const valid = trimmed.length >= 1 && trimmed.length <= TITLE_MAX;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (valid && !rename.isPending) rename.mutate(trimmed);
  }

  return (
    <ModalDialog title={text.rename} onClose={onClose} busy={rename.isPending} testId="chat-rename">
      <form className="flex flex-col gap-3" onSubmit={submit}>
        <label className="flex flex-col gap-1 text-sm">
          {text.renameLabel}
          <Input
            value={title}
            maxLength={TITLE_MAX}
            onChange={(event) => setTitle(event.target.value)}
          />
        </label>
        {rename.isError && <Alert variant="error">{chatErrorMessage(rename.error, text)}</Alert>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose} disabled={rename.isPending}>
            {text.cancel}
          </Button>
          <Button type="submit" disabled={!valid || rename.isPending}>
            {rename.isPending ? text.saving : text.save}
          </Button>
        </div>
      </form>
    </ModalDialog>
  );
}

function DeleteDialog({
  conversation,
  onClose,
  onDeleted,
}: {
  conversation: Conversation;
  onClose: () => void;
  onDeleted: (id: string) => void;
}) {
  const { language } = useLanguage();
  const text = chatCatalog(language);
  const remove = useMutation({
    mutationFn: () => deleteConversation(conversation.id),
    onSuccess: () => onDeleted(conversation.id),
  });
  return (
    <ModalDialog
      title={text.deleteTitle}
      onClose={onClose}
      busy={remove.isPending}
      testId="chat-delete"
    >
      <p className="text-sm">{text.deleteBody(conversation.title || text.untitled)}</p>
      {remove.isError && <Alert variant="error">{chatErrorMessage(remove.error, text)}</Alert>}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onClose} disabled={remove.isPending}>
          {text.cancel}
        </Button>
        <Button
          type="button"
          variant="destructive"
          disabled={remove.isPending}
          onClick={() => remove.mutate()}
        >
          {remove.isPending ? text.deleting : text.remove}
        </Button>
      </div>
    </ModalDialog>
  );
}
