import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { useAnnounce } from "@/components/ui/useAnnounce";
import { useToast } from "@/components/ui/useToast";
import { answered } from "@/lib/answered";
import { api } from "@/lib/api";
import { describeError, fieldErrors } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import { ROUND_REFRESH_MS } from "@/lib/refresh";
import type { Discussion, DiscussionEvent, DiscussionReviewDecision } from "@/lib/types";
import { REPLY_SENT } from "./discussionNotices";
import { replyNeedsRound, reviewedText } from "./discussionRules";
import { runView } from "./runEvents";
import { useDiscussionClosing } from "./useDiscussionClosing";
import { useDiscussionEvents } from "./useDiscussionEvents";
import { useDiscussionRuns } from "./useDiscussionRuns";
import { useMarkRead } from "./useMarkRead";

const EVENT_PAGE = 500;

/** Every stored event of the thread, oldest first, a page of the server's most at a time. */
async function allEvents(boardId: string, discussionId: string): Promise<DiscussionEvent[]> {
  const events: DiscussionEvent[] = [];
  for (;;) {
    const after = events.at(-1)?.seq ?? 0;
    const page = await api.listDiscussionEvents(boardId, discussionId, {
      after,
      limit: EVENT_PAGE,
    });
    events.push(...page);
    if (page.length < EVENT_PAGE) return events;
  }
}

/** What a saved reply did when it did not start a round, in the words of the toast. */
function replyNotice(discussion: Discussion) {
  // A comment in a thread closed by its opener: the reply's hint already said no agent answers.
  if (discussion.status === "closed") return null;
  switch (discussion.auto_run) {
    case "already_running":
      return {
        title: "The agents are already answering",
        description: "Your message is saved and joins the conversation; no second round starts.",
        variant: "info" as const,
      };
    case "thread_closed":
      return {
        title: "The discussion is closed",
        description: "The message is saved, but a closed discussion does not start a round.",
        variant: "warning" as const,
      };
    case "no_participants":
      return {
        title: "No agents in this discussion",
        description: "The message is saved; add agents before they can answer.",
        variant: "warning" as const,
      };
    default:
      return null;
  }
}

/** The thread and its stored events as the view shows them: read together, never one alone. */
interface Shown {
  discussion: Discussion;
  /** Null when the events could not be read. */
  events: readonly DiscussionEvent[] | null;
}

/**
 * One discussion for the view: the thread and its stored events (refetched while the agents answer
 * and the event stream is down), its server-sent events, the person's decision with the review
 * dialog, the reply that asks again (starting the round itself where the server does not), with
 * the Ticket it is about, closing and opening again, and the runs.
 *
 * The run's counts, its outcome and who stopped it are built from the thread and the events
 * together, which answer in either order. So the view shows `discussion` and `run` as one pair,
 * taken once both have answered and neither is being read again: never a new thread with old
 * events ("Stopped" before "Stopped by Ada", "0 of 3" before the answers), and nothing at all
 * before both. Events that could not be read leave `run` null and say so (`eventsFailed`).
 */
export function useDiscussionView(boardId: string, discussionId: string) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const announce = useAnnounce();
  const [reviewing, setReviewing] = useState<DiscussionReviewDecision | null>(null);
  const [reply, setReply] = useState("");
  // The Ticket the reply is about, by its key; empty for none.
  const [ticket, setTicket] = useState("");

  const invalidate = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: keys.discussion(boardId, discussionId) });
    void queryClient.invalidateQueries({ queryKey: keys.discussions(boardId) });
    void queryClient.invalidateQueries({ queryKey: keys.discussionInbox });
  }, [queryClient, boardId, discussionId]);

  const live = useDiscussionEvents(boardId, discussionId, invalidate);

  const query = useQuery({
    queryKey: keys.discussion(boardId, discussionId),
    queryFn: () => api.getDiscussion(boardId, discussionId),
    enabled: Boolean(boardId && discussionId),
    refetchInterval: (current) =>
      current.state.data?.run_state === "running" && !live ? ROUND_REFRESH_MS : false,
  });
  useMarkRead(boardId, discussionId, query.data !== undefined);
  const running = query.data?.run_state === "running";
  const events = useQuery({
    queryKey: keys.discussionEvents(boardId, discussionId),
    queryFn: () => allEvents(boardId, discussionId),
    enabled: Boolean(boardId && discussionId),
    refetchInterval: running && !live ? ROUND_REFRESH_MS : false,
  });
  const [shown, setShown] = useState<Shown | null>(null);
  const bothRead = answered(query, events) && !query.isFetching && !events.isFetching;
  if (bothRead && query.data) {
    const readEvents = events.data ?? null;
    // Adjusted while rendering, React's way to follow a change: set once per new pair.
    if (shown?.discussion !== query.data || shown.events !== readEvents) {
      setShown({ discussion: query.data, events: readEvents });
    }
  }
  const runs = useDiscussionRuns(boardId, discussionId, invalidate);
  const closing = useDiscussionClosing(boardId, discussionId, invalidate);

  const reviewMutation = useMutation({
    mutationFn: (input: { decision: DiscussionReviewDecision; reason: string }) =>
      api.reviewDiscussion(boardId, discussionId, input),
    onSuccess: (_discussion, input) => {
      setReviewing(null);
      invalidate();
      toast.push({ title: reviewedText(input.decision), variant: "success" });
    },
    onError: (error) => {
      toast.push({
        title: "Could not record the decision",
        description: describeError(error, undefined),
        variant: "error",
      });
    },
  });

  const replyMutation = useMutation({
    mutationFn: (content: string) =>
      api.postDiscussionMessage(boardId, discussionId, {
        content,
        ...(ticket.trim() ? { ticket: ticket.trim() } : {}),
      }),
    onSuccess: (discussion) => {
      setReply("");
      setTicket("");
      invalidate();
      announce(REPLY_SENT);
      if (replyNeedsRound(discussion)) runs.askRound();
      const notice = replyNotice(discussion);
      if (notice) toast.push(notice);
    },
    onError: (error) => {
      // An unknown Ticket is said under About Ticket, where it was typed.
      if (fieldErrors(error).some((entry) => entry.field === "ticket")) return;
      toast.push({
        title: "Could not send the reply",
        description: describeError(error, undefined),
        variant: "error",
      });
    },
  });

  return {
    query,
    /** The thread as shown, with the events beside it; undefined until both have answered. */
    discussion: shown?.discussion,
    run: shown?.events ? runView(shown.discussion, shown.events) : null,
    /** The stored events are in, so the run's counts are what the server holds. */
    eventsReady: Boolean(shown?.events),
    /** The events could not be read: no count, outcome or name of who stopped is shown. */
    eventsFailed: shown?.events === null,
    runs,
    live,
    invalidate,
    reviewing,
    setReviewing,
    review: (decision: DiscussionReviewDecision, reason: string) => {
      reviewMutation.mutate({ decision, reason });
    },
    reviewPending: reviewMutation.isPending,
    reply,
    setReply,
    ticket,
    setTicket,
    /** Why the server refused the last reply, for the field it names. */
    replyRefusal: replyMutation.error,
    closing,
    sendReply: () => {
      const content = reply.trim();
      if (content) replyMutation.mutate(content);
    },
    sending: replyMutation.isPending || runs.starting,
  };
}

export type DiscussionViewState = ReturnType<typeof useDiscussionView>;
