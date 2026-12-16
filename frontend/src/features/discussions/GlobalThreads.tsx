import { useId } from "react";
import { EmptyState } from "@/components/ui/empty-state";
import { KeptAnswer } from "@/components/ui/kept-answer";
import { QuietPlaceholder, SkeletonLine, SkeletonRows } from "@/components/ui/placeholder";
import { Section } from "@/components/ui/section";
import { Segmented, SegmentedPanel } from "@/components/ui/segmented";
import { answered } from "@/lib/answered";
import { describeError } from "@/lib/describeError";
import { BOARD_DISCUSSION_FILTERS } from "./boardDiscussionRules";
import { FilterRows } from "./BoardDiscussions";
import {
  GLOBAL_NOT_AVAILABLE,
  GLOBAL_THREADS,
  GLOBAL_THREADS_SENTENCE,
  globalThreadsLabel,
  isGlobalBoardMissing,
  noGlobalThread,
} from "./globalThreadRules";
import type { useGlobalBoard } from "./useGlobalBoard";
import { useGlobalThreads } from "./useGlobalThreads";

/**
 * Global threads on the Discussions page: one sentence on what they hold and where their private
 * threads are, then the questions that belong to no project, open or closed under the filter,
 * newest activity first, listed as a board lists its own discussions. Each is a
 * discussion on the global board and opens at that board's address in the same view as a
 * discussion on any board. Before the server has made the board, the section says quietly that
 * global threads are not available yet. The heading counts the threads under the filter shown,
 * once they have come, and the list follows the server as a board's list does.
 *
 * The board and then its threads are read one after the other, and the list comes in one step:
 * one placeholder holds its place (and the filter's) until both have answered. It is silent, as
 * it loads with the inbox, whose placeholder says what the page loads. A change of the filter keeps
 * the threads shown, dimmed and inert, until the other filter's have come.
 */
export function GlobalThreads({ board }: { board: ReturnType<typeof useGlobalBoard> }) {
  const idBase = useId();
  const boardId = board.data?.id ?? "";
  // Asks nothing until the board's id is known.
  const threads = useGlobalThreads(boardId);
  const loading = !answered(board) || (boardId !== "" && !answered(threads.query));
  // How many threads the filter shown finds (more than the list holds when it is cut); while
  // another filter loads, the kept list's count.
  const count = loading ? undefined : threads.query.data?.total;
  return (
    <Section
      title={GLOBAL_THREADS}
      count={count}
      level={2}
      trailing={
        loading ? (
          <QuietPlaceholder>
            <SkeletonLine className="h-8 w-36" />
          </QuietPlaceholder>
        ) : boardId ? (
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
      <p className="m-0 mb-3 text-[13.5px] text-[var(--muted-foreground)]">
        {GLOBAL_THREADS_SENTENCE}
      </p>
      {loading ? (
        <QuietPlaceholder>
          <SkeletonRows count={2} />
        </QuietPlaceholder>
      ) : boardId ? (
        BOARD_DISCUSSION_FILTERS.map(({ value }) => (
          <SegmentedPanel key={value} idBase={idBase} value={value} active={threads.filter}>
            {value === threads.filter ? (
              <KeptAnswer stale={threads.query.isPlaceholderData}>
                <FilterRows
                  boardId={boardId}
                  empty={noGlobalThread(threads.shown)}
                  label={globalThreadsLabel(threads.shown)}
                  state={threads.query}
                />
              </KeptAnswer>
            ) : null}
          </SegmentedPanel>
        ))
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
