import { ButtonLink } from "@/components/ui/button-link";
import { QuietPlaceholder, SkeletonLine } from "@/components/ui/placeholder";
import { TicketKey } from "@/features/cards/TicketKey";
import { inboxPath, WAITS_ON_DISCUSSION } from "@/features/discussions/inboxRules";
import { PrivateMark } from "@/features/discussions/PrivateMark";
import { isPrivate } from "@/features/discussions/privateThreadRules";
import { actionHref } from "@/features/loops/loopNextAction";
import { WithoutPlanChip } from "@/features/loops/WithoutPlanChip";
import type { DiscussionInboxRow, WaitingReferenceProposal } from "@/lib/types";
import type { WaitingRow } from "./boardSummaries";

/**
 * A Loop's row: the board, the Loop (marked "Without a plan" when it runs without one), what it
 * waits for and the link to the Loop page where the decision is made.
 */
export function WaitingLoopItem({
  row: { board, loop, action },
  selectable = false,
  selected = false,
  onToggleSelect,
}: {
  row: WaitingRow;
  selectable?: boolean | undefined;
  selected?: boolean | undefined;
  onToggleSelect?: (() => void) | undefined;
}) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      {selectable ? (
        <input
          type="checkbox"
          aria-label={`Select ${loop.name} for bulk close`}
          className="h-4 w-4 accent-[var(--primary)]"
          checked={selected}
          onChange={onToggleSelect}
        />
      ) : null}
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
        to={actionHref(board.id, loop.id, action)}
        size="sm"
        variant="secondary"
        aria-label={`${action.label ?? "Open Loop"}: ${loop.name}`}
      >
        {action.label ?? "Open Loop"}
      </ButtonLink>
    </li>
  );
}

/** A discussion's row, marked Private for a private thread, opening it on its Ticket or board. */
export function WaitingDiscussionItem({ discussion }: { discussion: DiscussionInboxRow }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="m-0 text-xs text-[var(--foreground-faint)]">
          {discussion.board_name}
          {discussion.ticket_key ? (
            <>
              {" · "}
              <TicketKey>{discussion.ticket_key}</TicketKey>
            </>
          ) : null}
        </p>
        <p className="m-0 flex flex-wrap items-baseline gap-x-2 text-[15px]">
          <span className="font-semibold text-[var(--foreground)]">{discussion.question}</span>
          {isPrivate(discussion) ? <PrivateMark /> : null}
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

/** What a board's row for a proposal to its reference material says it waits for. */
export const WAITS_ON_REFERENCE = "A proposal for the reference material waits for your decision.";

/**
 * A board whose reference material has a proposal waiting: the board, who proposed it, and the
 * link to the board's reference material page, where the proposal is shown beside the current text.
 */
export function WaitingReferenceItem({ proposal }: { proposal: WaitingReferenceProposal }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="m-0 text-xs text-[var(--foreground-faint)]">{proposal.board_name}</p>
        <p className="m-0 text-[15px] font-semibold text-[var(--foreground)]">
          Reference material, proposed by {proposal.author_name}
        </p>
        <p className="m-0 text-sm text-[var(--muted-foreground)]">{WAITS_ON_REFERENCE}</p>
      </div>
      <ButtonLink
        to={`/boards/${proposal.board_id}/reference`}
        size="sm"
        variant="secondary"
        aria-label={`Review proposal: ${proposal.board_name}`}
      >
        Review proposal
      </ButtonLink>
    </li>
  );
}

/** How many rows the list draws while it waits: about what a person who has work sees. */
const PLACEHOLDER_ROWS = ["first", "second", "third"] as const;

/**
 * The list while the boards are looked through: three rows the size of a Loop's row (the board, the
 * Loop, what it waits for and its button), in the list's frame. Quiet: the dashboard's grid says
 * what loads, so a screen reader hears the page once.
 */
export function WaitsPlaceholder() {
  return (
    <QuietPlaceholder>
      <div className="card-surface divide-y divide-[var(--border-soft)]">
        {PLACEHOLDER_ROWS.map((row) => (
          <div key={row} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
            <div className="flex min-w-0 flex-1 flex-col gap-1.5">
              <SkeletonLine className="h-3 w-24" />
              <SkeletonLine className="h-[18px] w-56 max-w-full" />
              <SkeletonLine className="w-72 max-w-full" />
            </div>
            <SkeletonLine className="h-8 w-28" />
          </div>
        ))}
      </div>
    </QuietPlaceholder>
  );
}
