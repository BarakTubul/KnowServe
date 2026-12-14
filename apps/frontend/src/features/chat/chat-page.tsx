import { useEffect } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { useAuth } from '@/features/auth/auth-context';
import { DepartmentSelectorDialog } from '@/features/departments/department-selector';
import { RequireDepartment } from '@/features/departments/require-department';
import { useLanguage } from '@/lib/i18n/language-context';
import { LanguageSelector } from '@/lib/i18n/language-selector';
import { chatCatalog } from './chat-messages';
import { ConversationList } from './conversation-list';
import { ConversationView } from './conversation-view';

interface LinkState {
  department?: string;
}

/**
 * Chat at `/chat` and `/chat/:conversationId` (FE-CHAT-01, 09). Everything below the department check is
 * keyed by the active department, so a department switch unmounts it: the stream is aborted, the open
 * conversation, the draft and the list are dropped, and the list loads again for the new department
 * (SEC-10). A logout leaves the protected routes, which unmounts the page the same way, and clears the
 * query cache.
 */
export function ChatPage() {
  const { identity, openDepartmentSelector } = useAuth();
  const { language } = useLanguage();
  const text = chatCatalog(language);
  const { conversationId } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const departmentId = identity?.active_department?.id ?? null;

  // An address opened from a list link remembers its department. After a switch it no longer belongs to
  // the new department, so it is treated as closed and the address goes back to `/chat`.
  const owner = (location.state as LinkState | null)?.department;
  const stale = conversationId !== undefined && owner !== undefined && owner !== departmentId;
  useEffect(() => {
    if (stale) void navigate('/chat', { replace: true });
  }, [stale, navigate]);
  const openId = stale ? undefined : conversationId;

  return (
    <main data-testid="chat-page" className="mx-auto flex max-w-5xl flex-col gap-4 p-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">{text.title}</h1>
        <div className="flex flex-wrap items-center gap-3">
          <LanguageSelector />
          <Link to="/dashboard" className="text-sm underline">
            {text.backToDashboard}
          </Link>
          {identity?.active_department && (
            <Button variant="outline" size="sm" onClick={openDepartmentSelector}>
              {text.changeDepartment}
            </Button>
          )}
        </div>
      </header>
      <RequireDepartment>
        {departmentId !== null && (
          <div
            key={departmentId}
            className="grid grid-cols-[minmax(0,1fr)] gap-6 md:grid-cols-[18rem_minmax(0,1fr)]"
          >
            <ConversationList
              activeId={openId}
              departmentId={departmentId}
              onDeleted={(id) => {
                if (id === openId) void navigate('/chat');
              }}
            />
            <ConversationView
              conversationId={openId}
              onCreated={(id) =>
                void navigate(`/chat/${encodeURIComponent(id)}`, {
                  replace: true,
                  state: { department: departmentId } satisfies LinkState,
                })
              }
            />
          </div>
        )}
      </RequireDepartment>
      <DepartmentSelectorDialog />
    </main>
  );
}
