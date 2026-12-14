import { Plus } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { usePageTitle } from "@/app/usePageTitle";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import {
  Placeholder,
  QuietPlaceholder,
  SkeletonLine,
  SkeletonRows,
} from "@/components/ui/placeholder";
import { Section } from "@/components/ui/section";
import { answered } from "@/lib/answered";
import { describeError } from "@/lib/describeError";
import { useDiscussionInbox } from "@/lib/queries";
import type { DiscussionInboxRow } from "@/lib/types";
import type { DiscussionRowItem } from "./discussionRowRules";
import { DiscussionRows } from "./DiscussionRows";
import { boardDiscussionPath } from "./discussionRules";
import { ASK_GLOBALLY } from "./globalThreadRules";
import { GlobalThreads } from "./GlobalThreads";
import {
  INBOX_GROUPS,
  inboxAside,
  inboxMark,
  inboxPath,
  inboxRowId,
  inboxSection,
  inboxWhere,
} from "./inboxRules";
import { NewDiscussionDialog } from "./NewDiscussionDialog";
import { isPrivate } from "./privateThreadRules";
import { useGlobalBoard } from "./useGlobalBoard";
import { useHeldSections } from "./useHeldSections";

type InboxItem = DiscussionRowItem & { row: DiscussionInboxRow };

function item(row: DiscussionInboxRow): InboxItem {
  return {
    id: inboxRowId(row),
    threadId: row.discussion_id,
    mark: inboxMark(row),
    title: row.title,
    aside: inboxAside(row),
    openedBy: { name: row.asked_by_name, kind: row.asked_by_type },
    openedAt: row.created_at,
    replies: row.reply_count,
    where: inboxWhere(row),
    unread: row.unread,
    private: isPrivate(row),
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
 *
 * Until the inbox has come, its three sections are one placeholder, the one that says what the
 * page loads; Ask globally's place is held until the global board has answered, so the button
 * neither comes in late beside the title nor stands where there is no global board.
 */
export function DiscussionsPage() {
  const inbox = useDiscussionInbox();
  usePageTitle({ page: "discussions" });
  const rows = inbox.data?.items ?? [];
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
            no project. A question on a board can have private threads with the agents, people and
            keys you choose, listed under the question on its page.
          </p>
        </div>
        {!answered(global) ? (
          <QuietPlaceholder>
            <SkeletonLine className="h-9 w-36" />
          </QuietPlaceholder>
        ) : globalId === null ? null : (
          <Button onClick={() => setAsking(true)}>
            <Plus size={15} aria-hidden="true" /> {ASK_GLOBALLY}
          </Button>
        )}
      </div>

      <div ref={ref} className="flex flex-col gap-8">
        {!answered(inbox) ? (
          <Placeholder what="your discussions">
            {INBOX_GROUPS.map((group) => (
              <div key={group.waitsFor} className="flex flex-col gap-2.5">
                <SkeletonLine className="h-3.5 w-40" />
                <SkeletonRows count={2} />
              </div>
            ))}
          </Placeholder>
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
            {inbox.data && inbox.data.total > rows.length ? (
              <p className="m-0 text-xs text-[var(--foreground-faint)]">
                {rows.length} of {inbox.data.total} discussions are listed.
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
