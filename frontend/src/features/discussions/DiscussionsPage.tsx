import { Plus } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { usePageTitle } from "@/app/usePageTitle";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Section } from "@/components/ui/section";
import { describeError } from "@/lib/describeError";
import { useDiscussionInbox } from "@/lib/queries";
import type { DiscussionInboxRow } from "@/lib/types";
import { DiscussionRows, type DiscussionRowItem } from "./DiscussionRows";
import { boardDiscussionPath } from "./discussionRules";
import { ASK_GLOBALLY } from "./globalThreadRules";
import { GlobalThreads } from "./GlobalThreads";
import {
  INBOX_GROUPS,
  inboxAside,
  inboxMark,
  inboxMeta,
  inboxPath,
  inboxRowId,
  inboxSection,
} from "./inboxRules";
import { NewDiscussionDialog } from "./NewDiscussionDialog";
import { useGlobalBoard } from "./useGlobalBoard";
import { useHeldSections } from "./useHeldSections";

type InboxItem = DiscussionRowItem & { row: DiscussionInboxRow };

function item(row: DiscussionInboxRow): InboxItem {
  return {
    id: inboxRowId(row),
    mark: inboxMark(row),
    question: row.question,
    aside: inboxAside(row),
    meta: inboxMeta(row),
    unread: row.unread,
    row,
  };
}

/**
 * The Discussions page is an inbox across every board the person may read: what waits for their
 * decision, where the agents are talking, and what was decided. A row opens the discussion as a
 * page of its Ticket or of its board, and says Unread when something in it is new for the person.
 * The inbox refetches every 30 s while visible and when a discussion's events arrive; while focus
 * is in the lists a row keeps its section (`useHeldSections`). A discussion on a Ticket or a
 * board starts there; a question that belongs to no project starts here with Ask globally, which
 * opens a thread on the global board, listed under Global threads (`GlobalThreads`). Without the
 * global board the page offers no button.
 */
export function DiscussionsPage() {
  const inbox = useDiscussionInbox();
  usePageTitle({ page: "discussions" });
  const rows = inbox.data?.items ?? [];
  const total = inbox.data?.total ?? 0;
  const { ref, held } = useHeldSections(rows);
  const global = useGlobalBoard();
  const globalId = global.data?.id ?? null;
  const [asking, setAsking] = useState(false);
  const navigate = useNavigate();

  return (
    <section className="mx-auto flex w-full max-w-[980px] flex-col gap-8">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h1 className="m-0 text-2xl font-semibold tracking-tight">Discussions</h1>
          <p className="mt-1.5 text-[15px] text-[var(--muted-foreground)]">
            Where the agents advise. You decide. A discussion starts from a Ticket with Ask the
            agents, from a board with New discussion, or here with Ask globally when it belongs to
            no project.
          </p>
        </div>
        {globalId === null ? null : (
          <Button onClick={() => setAsking(true)}>
            <Plus size={15} aria-hidden="true" /> {ASK_GLOBALLY}
          </Button>
        )}
      </div>

      <div ref={ref} className="flex flex-col gap-8">
        {inbox.isLoading ? (
          <p className="m-0 text-sm text-[var(--muted-foreground)]">Reading your discussions…</p>
        ) : inbox.error ? (
          <p role="alert" className="m-0 text-sm text-[var(--destructive)]">
            {describeError(inbox.error, "Could not read the discussions.")}
          </p>
        ) : rows.length === 0 ? (
          <EmptyState
            className="card-surface px-4 py-3.5"
            message="No discussions yet."
            detail="When you ask the agents about a Ticket, start a discussion on a board or ask globally, it shows up here."
          />
        ) : (
          <>
            {INBOX_GROUPS.map((group) => {
              const items = rows
                .filter((row) => inboxSection(row, held) === group.waitsFor)
                .map(item);
              return (
                <Section key={group.waitsFor} title={group.title} count={items.length} level={2}>
                  {items.length === 0 ? (
                    <EmptyState message={group.empty} />
                  ) : (
                    <DiscussionRows
                      rows={items}
                      label={group.title}
                      hrefFor={(entry) => inboxPath(entry.row)}
                    />
                  )}
                </Section>
              );
            })}
            {total > rows.length ? (
              <p className="m-0 text-xs text-[var(--foreground-faint)]">
                {rows.length} of {total} discussions are listed.
              </p>
            ) : null}
          </>
        )}
      </div>

      <GlobalThreads board={global} />
      {globalId === null ? null : (
        <NewDiscussionDialog
          key={asking ? "open" : "closed"}
          global
          open={asking}
          boardId={globalId}
          onClose={() => setAsking(false)}
          onCreated={(id) => {
            setAsking(false);
            void navigate(boardDiscussionPath(globalId, id));
          }}
        />
      )}
    </section>
  );
}
