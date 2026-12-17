import type { LoopSummary, WorkflowMode } from "@/lib/types";

/** One Loop ready to be quick-closed or fixed from an overview list. */
export interface CloseableLoopTarget {
  boardId: string;
  boardName?: string | undefined;
  workflowMode: WorkflowMode;
  loopId: string;
  loopKey: string;
  loopName: string;
  goal: string;
  withoutPlan: boolean;
  ticketsCompleted: number;
  ticketsTotal: number;
  openPocDecisions: number;
  missingOpen: number;
  version?: number | undefined;
}

/**
 * Build a closeable target from a board + Loop summary (and optional known Loop version). Which
 * Loops may be closed so is the server's word: the summary's `can_quick_close`.
 */
export function toCloseableTarget(
  board: { id: string; name?: string | undefined; workflow_mode: WorkflowMode },
  summary: LoopSummary,
  version?: number,
): CloseableLoopTarget {
  const missingOpen = summary.poc_decisions.missing_open;
  const openPocDecisions = Math.max(0, summary.poc_decisions.open - missingOpen);
  return {
    boardId: board.id,
    boardName: board.name,
    workflowMode: board.workflow_mode,
    loopId: summary.id,
    loopKey: summary.key,
    loopName: summary.name,
    goal: summary.goal,
    withoutPlan: summary.without_plan,
    ticketsCompleted: summary.tickets.completed,
    ticketsTotal: summary.tickets.total,
    openPocDecisions,
    missingOpen,
    version,
  };
}
