import type { WorkflowMode } from "./board";
import type { DocumentKind, ExecutionPolicy, LoopStage } from "./loop";
import type { PocCounts } from "./poc";

/** Who a Loop waits for now: a person's decision, an agent's document, anyone, or nobody. */
export type LoopWaitingOn = "person" | "agent" | "anyone" | "nobody";

/**
 * One Loop as `GET /boards/{id}/loop-summaries` gives it (the rows of the `loop_summaries` tool):
 * computed by the server from what the Loop records, never written by anyone.
 */
export interface LoopSummary {
  id: string;
  key: string;
  name: string;
  goal: string;
  stage: LoopStage;
  execution_policy?: ExecutionPolicy | undefined;
  /** The Loop runs its Tickets without a plan (`Loop.without_plan`). */
  without_plan: boolean;
  /** One sentence for a worker; the UI words its own line from the fields below. */
  next: string;
  waiting_on: LoopWaitingOn;
  /** The decision a person takes next, as the server's rule names it; null when there is none. */
  person_action: PersonAction | null;
  /** That decision closes the Loop at once, with no QA, and the server accepts it. */
  can_quick_close: boolean;
  execution_allowed: boolean;
  tickets: {
    ready: number;
    needs_input: number;
    blocked: number;
    /** Never completed before the Loop was completed or cancelled. */
    not_done: number;
    completed: number;
    total: number;
    /** Needs input, or ready and a person's task. */
    needs_person: number;
    /** Done, and awaiting a person's confirmation of a task it depends on. */
    awaiting_confirmation: number;
    by_column: Record<string, number>;
  };
  /** Each document's state and current revision, e.g. `approved r3` or `empty`. */
  documents: Record<DocumentKind, string>;
  /** The Loop's POC decisions and what is missing from a person, counted. */
  poc_decisions: PocCounts;
}

export interface LoopSummaries {
  board_id: string;
  loops: LoopSummary[];
  count: number;
}

/** The decision a person takes next in a Loop, as the server names it (`person_action`). */
export type PersonAction =
  | "approve_analysis"
  | "approve_roadmap"
  | "clear_wait"
  | "confirm_ticket"
  | "accept_work"
  | "close_loop"
  | "review_qa";

/**
 * One row of `GET /loops/waiting`: a Loop whose next step is a person's decision (`kind` `next`),
 * or whose POC decisions or missing things call a person (`kind` `poc`, `review_decisions`).
 */
export interface WaitingLoop {
  board_id: string;
  board_name: string;
  workflow_mode: WorkflowMode;
  kind: "next" | "poc";
  action: PersonAction | "review_decisions";
  loop: LoopSummary;
}

/** A board in use as `GET /loops/waiting` counts it: its open Loops, and those a person decides. */
export interface BoardLoops {
  board_id: string;
  open: number;
  waiting: number;
}

/** What waits for a person across the boards in use, by the server's one rule. */
export interface WaitingLoops {
  items: WaitingLoop[];
  total: number;
  boards: BoardLoops[];
  /** The boards in use whose database could not be read; they count nothing. */
  unreadable: string[];
}
