import { useQuery } from "@tanstack/react-query";
import { isTalking } from "@/features/discussions/discussionRules";
import { ticketDiscussionsInOrder } from "@/features/discussions/inboxRules";
import { answered } from "@/lib/answered";
import { api } from "@/lib/api";
import { keys } from "@/lib/queries";
import type { Discussion } from "@/lib/types";

/** How often the tab looks again while the agents answer in one of the Ticket's discussions. */
const WHILE_TALKING_MS = 15_000;

function talkingIn(threads: Discussion[] | undefined): number | false {
  return (threads ?? []).some(isTalking) ? WHILE_TALKING_MS : false;
}

/**
 * The Ticket's discussions in one request (`listTicketDiscussions`), read as the Ticket opens so
 * the Discussions tab's count is right at once. Each thread comes with its newest round's verdict
 * and sides (`synthesis`), so the tab reads no thread on its own. `rows` are the threads in the
 * tab's order; `loading` until the list has answered. While the agents answer in one of them it
 * looks again every 15 s.
 */
export function useTicketDiscussions(boardId: string, cardId: string) {
  const list = useQuery({
    queryKey: keys.ticketDiscussions(boardId, cardId),
    queryFn: () => api.listTicketDiscussions(boardId, cardId),
    refetchInterval: (query) => talkingIn(query.state.data),
  });
  return {
    count: list.data?.length,
    loading: !answered(list),
    error: list.error,
    rows: ticketDiscussionsInOrder(list.data ?? []),
  };
}

export type TicketDiscussions = ReturnType<typeof useTicketDiscussions>;
