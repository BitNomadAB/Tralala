import type { TicketState, WaitingFor, Workplace } from "./work";

export interface LoopAgentPreferences {
  loop_id: string;
  analysis_agent_id: string | null;
  roadmap_agent_id: string | null;
  qa_agent_id: string | null;
}

export type ExecutionPolicy = "gated" | "analysis_gate" | "autopilot";

export type LoopStage =
  | "draft"
  | "analysis_review"
  | "planning"
  | "roadmap_review"
  | "ready"
  | "in_progress"
  | "replanning"
  | "awaiting_qa"
  | "completed"
  | "cancelled";

export type DocumentKind = "info" | "analysis_ai" | "analysis" | "roadmap_ai" | "roadmap";

export type DocumentState =
  "empty" | "draft" | "ready_for_review" | "approved" | "changes_requested" | "stale";

export interface LoopDocument {
  loop_id: string;
  kind: DocumentKind;
  state: DocumentState;
  current_revision_id: string | null;
  current_revision_number: number | null;
  current_content: string | null;
  current_payload: Record<string, unknown> | null;
  current_created_at: string | null;
  /**
   * How the current revision came about: a run's agent and model, `rendered` for a view rendered
   * from the structure, `written` for one a board agent wrote for people (absent before PLN-007).
   */
  current_provenance?: Record<string, unknown> | undefined;
  approved_revision_id: string | null;
  approved_revision_number: number | null;
  approved_content: string | null;
  stale: boolean;
  stale_reasons: string[];
  revisions: {
    id: string;
    revision_number: number;
    status: string;
    author_name: string;
    author_actor_type: string;
    created_at: string;
  }[];
}

export interface LoopDocuments {
  loop_id: string;
  loop_version: number;
  documents: Record<DocumentKind, LoopDocument>;
  approvals: Record<string, Record<string, unknown> | null>;
}

/** A person's decision on an analysis or a RoadMap. */
export type PlanReviewDecision = "approved" | "changes_requested";

/** A decision on an analysis or a RoadMap, bound to the revisions the person saw, by kind. */
export interface PlanReviewInput {
  decision: PlanReviewDecision;
  version: number;
  revisions: Record<string, string>;
  feedback?: string;
}

/** What QA a person records with the acceptance; the server's default is `not_tested`. */
export type QaStatus = "not_tested" | "tested_with_issues" | "passed" | "fasttrack_verified";

/**
 * What the acceptance carries of the open delivery Tickets: those a signed-in person calls done
 * (`completed_tickets`), which the acceptance completes, and with `accept_unfinished` those the
 * person saw as not done (`unfinished_ids`), which then read `not_done`.
 */
export type ChoiceFields =
  | { completed_tickets?: string[]; accept_unfinished?: false }
  | { completed_tickets?: string[]; accept_unfinished: true; unfinished_ids: string[] };

/**
 * Accepting a Loop's implementation. With `completed_tickets` and `unfinished_ids` together they
 * must name every Ticket not completed; another set on the server is `409 unfinished_changed`.
 */
export type AcceptImplementationInput = ChoiceFields & {
  version: number;
  accepted: boolean;
  /** Not read for a Loop without a plan, which has no QA. */
  qa_status?: QaStatus;
  /** With `passed`: what was tested and its results. */
  attestation?: Record<string, string>;
  note?: string;
  /** Approve all open POC decisions (kind `decision`) on the Loop before closing. */
  accept_open_poc_decisions?: boolean;
};

/** Which document to reset, and the Loop's version the reset was asked against. */
export interface ScopeResetInput {
  readonly scope: "analysis" | "roadmap";
  readonly version: number;
}

/** What resetting an analysis or a RoadMap cleared, and the Loop's version after it. */
export interface ScopeReset {
  scope: string;
  approval_id: string | null;
  cleared: string[];
  version: number;
}

export interface LoopApproval {
  id: string;
  loop_id: string;
  scope: string;
  decision: string;
  reviewer_actor_id: string;
  reviewer_name: string;
  feedback: string;
  revisions: Record<string, string>;
  created_at: string;
}

/** An incomplete Phase that work waits for. */
export interface PhaseBlocker {
  type: "phase";
  id: string;
  reason: string;
  /** Null when the Phase is no longer in the plan. */
  phase_number: number | null;
  name: string;
}

/**
 * An incomplete Ticket or pre-Phase gate that work waits for, by its planned id. A Phase held by
 * its own open Tickets names neither key nor title.
 */
export interface TicketBlocker {
  type: "ticket";
  id: string;
  reason: string;
  key?: string | null;
  title?: string;
}

export type LoopBlocker = PhaseBlocker | TicketBlocker;

/** A person's task not confirmed yet, which a Ticket awaiting confirmation is held up by. */
export interface Confirmation {
  /** The planned Ticket's id, as a blocker names it. */
  id: string;
  key: string;
  title: string;
}

export interface PlanTicketView {
  id: string;
  key: string;
  title: string;
  phase_id: string;
  phase_number: number;
  objective: string;
  instructions: string;
  required_actor: "any" | "human";
  execution_mode: "normal" | "pre_phase_gate";
  acceptance_criteria: string[];
  expected_evidence: string[];
  human_action_reason: string;
  human_instructions: string;
  prerequisite_ticket_ids: string[];
  prerequisite_phase_ids: string[];
  card_id: string | null;
  completed_at: string | null;
  ready: boolean;
  blockers: LoopBlocker[];
  /**
   * Its blockers lead only to persons' tasks not confirmed yet (`confirmations`): it may be worked
   * and completed, and is then done, awaiting their confirmation. `ready` stays false.
   */
  awaiting_confirmation: boolean;
  confirmations: Confirmation[];
  human_action_required: boolean;
  downstream_phase_numbers: number[];
  workplace: Workplace;
  waiting_for: WaitingFor;
  /** Null once the Ticket is completed. */
  state: TicketState | null;
}

export interface PlanPhaseView {
  id: string;
  number: number;
  name: string;
  objective: string;
  entry_conditions: string[];
  exit_conditions: string[];
  prerequisite_phase_ids: string[];
  prerequisite_ticket_ids: string[];
  state: "pending" | "active" | "complete";
  blocked_by: LoopBlocker[];
  tickets: PlanTicketView[];
}

export interface LoopPlanView {
  loop_id: string;
  plan_id: string | null;
  revision_number: number | null;
  status: string;
  activated_at: string | null;
  approved_at: string | null;
  phases: PlanPhaseView[];
  warnings: { code: string; message: string }[];
}

/** A Ticket added outside the plan while it executes; it never blocks the plan or completion. */
export interface UnplannedTicket {
  id: string;
  key: string | null;
  title: string;
  completed_at: string | null;
  archived_at: string | null;
  workplace: Workplace;
  waiting_for: WaitingFor;
  /** Null once the Ticket is completed. */
  state: TicketState | null;
}

/**
 * A Ticket a plan published that is not completed. Accepting the implementation is refused while
 * there is one, unless the person accepts without them.
 */
export interface OpenDeliveryTicket {
  id: string;
  ticket_key: string | null;
  title: string;
  completed_at: string | null;
  archived_at: string | null;
}

/** A note in a Loop's log: what belongs to the Loop and to no single Ticket. */
export interface LoopNote {
  id: string;
  loop_id: string;
  author_actor_id: string;
  author_actor_type: string;
  author_name: string;
  content: string;
  human_content?: string | null;
  created_at: string;
}

/** A page of notes, oldest first, and how many the Loop holds. */
export interface LoopNotePage {
  notes: LoopNote[];
  count: number;
}

export interface LoopReadiness {
  loop_id: string;
  stage: LoopStage;
  execution_allowed: boolean;
  blocked_reason: { code: string; message: string; stage?: string } | null;
  items: PlanTicketView[];
  phases: PlanPhaseView[];
  unplanned: UnplannedTicket[];
  open_delivery: OpenDeliveryTicket[];
}

export interface QaCycle {
  id: string;
  loop_id: string;
  cycle_number: number;
  status: string;
  card_id: string | null;
  instruction_revision: number;
  delivery_baseline: string;
  ai_instructions: Record<string, unknown>;
  human_instructions: Record<string, unknown>;
  results: {
    id: string;
    scenario_id: string;
    instruction_revision: number;
    status: string;
    reason: string;
    evidence: string;
    actor_name: string;
    actor_type: string;
    tested_baseline: string;
    created_at: string;
  }[];
  created_at: string;
  updated_at: string;
  decided_at: string | null;
  decision_note: string;
}

export interface Loop {
  id: string;
  board_id: string;
  name: string;
  goal: string;
  key: string;
  key_prefix: string;
  sequence: number;
  stage: LoopStage;
  execution_policy?: ExecutionPolicy | undefined;
  version: number;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  cancelled_at: string | null;
  completed_at: string | null;
  history_id: string | null;
  /**
   * The Loop runs its Tickets without a plan: it has none, and its Tickets put it in progress
   * (`ready`, `in_progress`) until a person closes it in one decision, with no QA (`completed`).
   */
  without_plan: boolean;
  documents: Record<DocumentKind, LoopDocument>;
  plan: {
    plan_id: string;
    revision_number: number;
    activated_at: string | null;
    phase_count: number;
    ticket_total: number;
    ticket_completed: number;
  } | null;
  qa: {
    cycle_id: string;
    cycle_number: number;
    status: string;
    card_id: string | null;
    open: boolean;
  } | null;
  progress: {
    ticket_total: number;
    ticket_completed: number;
    ticket_archived_incomplete: number;
  };
  warnings: { code: string; message: string; kind?: string; reasons?: string[] }[];
}
