import { Plus } from "lucide-react";
import { useId } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Placeholder, SkeletonRows } from "@/components/ui/placeholder";
import { Section } from "@/components/ui/section";
import { Segmented, SegmentedPanel } from "@/components/ui/segmented";
import { answered } from "@/lib/answered";
import { describeError } from "@/lib/describeError";
import { shownOf } from "@/lib/shownOf";
import type { Discussion } from "@/lib/types";
import {
  BOARD_DISCUSSION_FILTERS,
  boardDiscussionAside,
  boardDiscussionMark,
  noBoardDiscussion,
} from "./boardDiscussionRules";
import { threadRowParts, type DiscussionRowItem } from "./discussionRowRules";
import { DiscussionRows } from "./DiscussionRows";
import { boardDiscussionPath } from "./discussionRules";
import { NewDiscussionDialog } from "./NewDiscussionDialog";
import { useBoardDiscussions } from "./useBoardDiscussions";

function item(discussion: Discussion): DiscussionRowItem {
  return {
    ...threadRowParts(discussion),
    mark: boardDiscussionMark(discussion),
    aside: boardDiscussionAside(discussion),
  };
}

/**
 * The rows under one filter, or `empty` while there are none: the board's own threads on its page,
 * and the global board's under Global threads on the Discussions page. `label` names the list;
 * until the filter's answer comes its rows are drawn in its place and their name is read once
 * ("Loading the open discussions…").
 */
export function FilterRows({
  boardId,
  empty,
  label,
  state,
}: {
  boardId: string;
  empty: string;
  label: string;
  state: ReturnType<typeof useBoardDiscussions>["query"];
}) {
  if (!answered(state)) {
    return (
      <Placeholder what={`the ${label.toLowerCase()}`}>
        <SkeletonRows count={3} className="[&>*]:h-16" />
      </Placeholder>
    );
  }
  if (state.error) {
    return (
      <p role="alert" className="m-0 text-sm text-[var(--destructive)]">
        {describeError(state.error, "Could not read the discussions.")}
      </p>
    );
  }
  const rows = (state.data?.items ?? []).map(item);
  if (rows.length === 0) {
    return <EmptyState className="card-surface px-4 py-3.5" message={empty} />;
  }
  // The server sends a page of threads: when it counts more, the list says so.
  const cut = shownOf(rows.length, state.data?.total, "threads");
  return (
    <>
      <DiscussionRows
        rows={rows}
        label={label}
        hrefFor={(row) => boardDiscussionPath(boardId, row.id)}
      />
      {cut ? <p className="m-0 mt-2 text-xs text-[var(--foreground-faint)]">{cut}</p> : null}
    </>
  );
}

/**
 * The board's own discussions, the ones on no Ticket, beside its Loops: open or closed under the
 * filter, newest activity first, each row marked when something in it is new for the reader and
 * opening the discussion's page. "New discussion" starts one; an archived board's list can be
 * read, but nothing started.
 */
export function BoardDiscussions({ boardId, readOnly }: { boardId: string; readOnly: boolean }) {
  const navigate = useNavigate();
  const idBase = useId();
  const board = useBoardDiscussions(boardId);
  return (
    <Section
      title="Discussions"
      level={2}
      trailing={
        <div className="flex flex-wrap items-center gap-2">
          <Segmented
            label="Show discussions"
            value={board.filter}
            options={BOARD_DISCUSSION_FILTERS}
            onChange={board.setFilter}
            idBase={idBase}
          />
          {readOnly ? null : (
            <Button size="sm" variant="secondary" onClick={() => board.setCreating(true)}>
              <Plus size={15} aria-hidden="true" /> New discussion
            </Button>
          )}
        </div>
      }
    >
      {BOARD_DISCUSSION_FILTERS.map(({ value }) => (
        <SegmentedPanel key={value} idBase={idBase} value={value} active={board.filter}>
          {value === board.filter ? (
            <FilterRows
              boardId={boardId}
              empty={noBoardDiscussion(value, readOnly)}
              label={value === "open" ? "Open discussions" : "Closed discussions"}
              state={board.query}
            />
          ) : null}
        </SegmentedPanel>
      ))}
      {readOnly ? null : (
        <NewDiscussionDialog
          key={board.creating ? "open" : "closed"}
          open={board.creating}
          boardId={boardId}
          onClose={() => board.setCreating(false)}
          onCreated={(id) => {
            board.setCreating(false);
            void navigate(boardDiscussionPath(boardId, id));
          }}
        />
      )}
    </Section>
  );
}
