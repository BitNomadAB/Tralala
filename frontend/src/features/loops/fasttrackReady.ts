import type { LoopSummary, WorkflowMode } from "@/lib/types";
import { isFinished } from "./loopNextAction";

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

/** Whether a Loop's work is done and eligible for one-click verification close. */
export function isReadyToQuickClose(summary: LoopSummary, workflowMode: WorkflowMode): boolean {
  if (isFinished(summary.stage)) return false;
  if (summary.stage !== "ready" && summary.stage !== "in_progress") return false;
  if (!summary.without_plan && workflowMode !== "fasttrack") return false;
  const { tickets } = summary;
  return (
    tickets.total > 0 &&
    tickets.completed === tickets.total &&
    tickets.needs_input === 0 &&
    tickets.needs_person === 0 &&
    tickets.blocked === 0
  );
}

/** Build a closeable target from a board + Loop summary (and optional known Loop version). */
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
