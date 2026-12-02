import { ButtonLink } from "@/components/ui/button-link";
import { inboxPath, WAITS_ON_DISCUSSION } from "@/features/discussions/inboxRules";
import { loopHref } from "@/features/loops/loopNextAction";
import { WithoutPlanChip } from "@/features/loops/WithoutPlanChip";
import type { DiscussionInboxRow } from "@/lib/types";
import type { WaitingRow } from "./boardSummaries";

/**
 * A Loop's row: the board, the Loop (marked "Without a plan" when it runs without one), what it
 * waits for and the link to the Loop page where the decision is made.
 */
export function WaitingLoopItem({ row: { board, loop, action } }: { row: WaitingRow }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="m-0 text-xs text-[var(--foreground-faint)]">{board.name}</p>
        <p className="m-0 flex flex-wrap items-baseline gap-x-2 text-[15px]">
          <span className="font-semibold text-[var(--foreground)]">{loop.name}</span>
          <span className="font-mono text-xs text-[var(--foreground-faint)]">{loop.key}</span>
          {loop.without_plan ? <WithoutPlanChip /> : null}
        </p>
        <p className="m-0 text-sm text-[var(--muted-foreground)]">{action.waiting}</p>
      </div>
      <ButtonLink
        to={loopHref(board.id, loop.id, action.tab)}
        size="sm"
        variant="secondary"
        aria-label={`${action.label ?? "Open Loop"}: ${loop.name}`}
      >
        {action.label ?? "Open Loop"}
      </ButtonLink>
    </li>
  );
}

/** A discussion's row, opening the discussion on its Ticket or on its board. */
export function WaitingDiscussionItem({ discussion }: { discussion: DiscussionInboxRow }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="m-0 text-xs text-[var(--foreground-faint)]">
          {discussion.board_name}
          {discussion.ticket_key ? (
            <span className="font-mono"> · {discussion.ticket_key}</span>
          ) : null}
        </p>
        <p className="m-0 text-[15px] font-semibold text-[var(--foreground)]">
          {discussion.question}
        </p>
        <p className="m-0 text-sm text-[var(--muted-foreground)]">{WAITS_ON_DISCUSSION}</p>
      </div>
      <ButtonLink
        to={inboxPath(discussion)}
        size="sm"
        variant="secondary"
        aria-label={`Open discussion: ${discussion.question}`}
      >
        Open discussion
      </ButtonLink>
    </li>
  );
}
