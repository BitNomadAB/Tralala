import type { Answerable } from "@/lib/answered";
import { describeError } from "@/lib/describeError";
import { useLoopSummaries, useReadiness } from "@/lib/queries";

/**
 * What the dialogs that close a Loop decide on and warn about: the delivery Tickets not done and the
 * work outside the plan (the readiness), and the POC decisions not answered (the board's Loop
 * summaries, which the page has usually read already). `queries` is what the dialog waits for
 * before it draws its choices and buttons, so a warning never comes in above them later and Accept
 * or Close is never offered on a list that has not come.
 */
export function useClosingFacts(boardId: string, loopId: string) {
  const readiness = useReadiness(boardId, loopId);
  const summaries = useLoopSummaries(boardId);
  const queries: readonly Answerable[] = [readiness, summaries];
  const poc = summaries.data?.loops.find((entry) => entry.id === loopId)?.poc_decisions;
  const openDecisions = poc?.open ?? 0;
  const missingOpen = poc?.missing_open ?? 0;
  return {
    queries,
    /** Delivery Tickets not done; empty once known to be none, or when the readiness failed. */
    unfinished: readiness.data?.open_delivery ?? [],
    /** Tickets outside the plan; as `unfinished`. */
    unplanned: readiness.data?.unplanned ?? [],
    /** All open POC + missing records on the Loop; 0 when the summaries could not say. */
    openDecisions,
    /** Open POC decisions (`kind === "decision"`), excluding missing-from-person records. */
    openPocDecisions: Math.max(0, openDecisions - missingOpen),
    /** Open missing-from-person records (`kind === "missing"`). */
    missingOpen,
    /** Why the readiness could not be read, once it failed: the server still checks it on accept. */
    unread:
      readiness.data === undefined && readiness.error
        ? describeError(
            readiness.error,
            "What is still open could not be read. Tralala checks it again when you decide.",
          )
        : null,
  };
}
