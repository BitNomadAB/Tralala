import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { SkeletonRows } from "@/components/ui/placeholder";
import { DiscussionRows, type DiscussionRowItem } from "@/features/discussions/DiscussionRows";
import {
  noTicketDiscussion,
  ticketDiscussionAside,
  ticketDiscussionMark,
  ticketDiscussionMeta,
} from "@/features/discussions/inboxRules";
import { describeError } from "@/lib/describeError";
import type { Discussion } from "@/lib/types";
import { TabPlaceholder } from "./TabPlaceholder";
import type { TicketDiscussions as TicketDiscussionsState } from "./useTicketDiscussions";

function item(discussion: Discussion): DiscussionRowItem {
  return {
    id: discussion.id,
    mark: ticketDiscussionMark(discussion),
    question: discussion.goal,
    aside: ticketDiscussionAside(discussion),
    meta: ticketDiscussionMeta(discussion),
  };
}

/**
 * The Discussions tab: the Ticket's discussions as rows (the verdict or the state while the
 * agents answer, the question, what it waits for or the decision, and the agents, sides, round,
 * who asked and when), each opening the discussion where the Ticket is shown (`hrefFor`). With
 * none it says so and offers "Ask the agents" (`onAsk`, absent on a read-only Ticket). Until the
 * list and every thread in it have come, their place holds rows, so the list comes in one step.
 */
export function TicketDiscussions({
  discussions,
  hrefFor,
  onAsk,
  shown,
}: {
  discussions: TicketDiscussionsState;
  hrefFor: (discussionId: string) => string;
  onAsk: (() => void) | undefined;
  /** The Discussions tab is the one on screen. */
  shown: boolean;
}) {
  if (discussions.error) {
    return (
      <p role="alert" className="m-0 text-sm text-[var(--destructive)]">
        {describeError(discussions.error, "Could not read the discussions.")}
      </p>
    );
  }
  if (discussions.loading) {
    return (
      <TabPlaceholder shown={shown} what="the discussions">
        <SkeletonRows count={Math.max(discussions.count ?? 2, 1)} />
      </TabPlaceholder>
    );
  }
  if (discussions.rows.length === 0) {
    return (
      <div className="grid justify-items-start gap-3">
        <EmptyState message={noTicketDiscussion(onAsk === undefined)} />
        {onAsk ? (
          <Button variant="secondary" size="sm" onClick={onAsk}>
            Ask the agents
          </Button>
        ) : null}
      </div>
    );
  }
  return (
    <DiscussionRows
      rows={discussions.rows.map(item)}
      label="Discussions"
      hrefFor={(row) => hrefFor(row.id)}
    />
  );
}
