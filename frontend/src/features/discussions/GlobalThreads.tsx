import { useId } from "react";
import { EmptyState } from "@/components/ui/empty-state";
import { Section } from "@/components/ui/section";
import { Segmented, SegmentedPanel } from "@/components/ui/segmented";
import { describeError } from "@/lib/describeError";
import { BOARD_DISCUSSION_FILTERS } from "./boardDiscussionRules";
import { FilterRows } from "./BoardDiscussions";
import {
  GLOBAL_NOT_AVAILABLE,
  GLOBAL_THREADS,
  globalThreadsLabel,
  isGlobalBoardMissing,
  noGlobalThread,
} from "./globalThreadRules";
import { useBoardDiscussions } from "./useBoardDiscussions";
import type { useGlobalBoard } from "./useGlobalBoard";

/**
 * Global threads on the Discussions page: the questions that belong to no project, open or closed
 * under the filter, newest activity first, listed as a board lists its own discussions. Each is a
 * discussion on the global board and opens at that board's address in the same view as a
 * discussion on any board. Before the server has made the board, the section says quietly that
 * global threads are not available yet.
 */
export function GlobalThreads({ board }: { board: ReturnType<typeof useGlobalBoard> }) {
  const idBase = useId();
  const boardId = board.data?.id ?? "";
  // Asks nothing until the board's id is known.
  const threads = useBoardDiscussions(boardId);
  return (
    <Section
      title={GLOBAL_THREADS}
      level={2}
      trailing={
        boardId ? (
          <Segmented
            label="Show global threads"
            value={threads.filter}
            options={BOARD_DISCUSSION_FILTERS}
            onChange={threads.setFilter}
            idBase={idBase}
          />
        ) : null
      }
    >
      {boardId ? (
        BOARD_DISCUSSION_FILTERS.map(({ value }) => (
          <SegmentedPanel key={value} idBase={idBase} value={value} active={threads.filter}>
            {value === threads.filter ? (
              <FilterRows
                boardId={boardId}
                empty={noGlobalThread(value)}
                label={globalThreadsLabel(value)}
                state={threads.query}
              />
            ) : null}
          </SegmentedPanel>
        ))
      ) : board.isLoading ? (
        <p className="m-0 text-sm text-[var(--muted-foreground)]">Reading the global threads…</p>
      ) : isGlobalBoardMissing(board.error) ? (
        <EmptyState className="card-surface px-4 py-3.5" message={GLOBAL_NOT_AVAILABLE} />
      ) : (
        <p role="alert" className="m-0 text-sm text-[var(--destructive)]">
          {describeError(board.error, "Could not read the global threads.")}
        </p>
      )}
    </Section>
  );
}
