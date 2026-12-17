import type { DefaultExecutionPolicy, WorkflowMode } from "./board";
import type {
  DocumentKind,
  DocumentState,
  ExecutionPolicy,
  LoopStage,
  PlanPhaseView,
  UnplannedTicket,
} from "./loop";
import type { PocCounts } from "./poc";
import type { WorkInstructionMode } from "./workInstruction";

/** A document as the overview shows it: its state and size, never its text. */
export interface LoopOverviewDocument {
  state: DocumentState;
  revision_id: string | null;
  revision_number: number | null;
  approved_revision_number: number | null;
  characters: number;
  lines: number;
  /** Who wrote the current revision and how, never its inputs. */
  provenance: Record<string, unknown>;
  stale_reasons: string[];
}

/** One of the Loop's newest notes, its content cut to 500 characters. */
export interface LoopOverviewNote {
  id: string;
  loop_id: string;
  author_actor_id: string;
  author_actor_type: string;
  author_name: string;
  content: string;
  human_content: string | null;
  created_at: string;
  /** The content was longer than the overview shows. */
  truncated: boolean;
}

/**
 * One Loop as `GET /boards/{id}/loops/{loop_id}/overview` gives it: the answer of the worker tool
 * `read_loop`, field for field, so a person's session and a worker read the same shape.
 */
export interface LoopOverview {
  board: {
    id: string;
    workflow_mode: WorkflowMode;
    default_execution_policy: DefaultExecutionPolicy;
  };
  loop: {
    id: string;
    key: string;
    name: string;
    goal: string;
    stage: LoopStage;
    execution_policy: ExecutionPolicy;
    /** What a decision about the Loop itself binds to. */
    version: number;
  };
  execution_allowed: boolean;
  blocked_reason: { code: string; message: string; stage?: string } | null;
  /** Where a person takes the Loop's next decision, or null when it is no person's decision. */
  decision_link: string | null;
  documents: Record<DocumentKind, LoopOverviewDocument>;
  phases: {
    id: string;
    number: number;
    name: string;
    state: PlanPhaseView["state"];
    tickets: number;
    completed: number;
  }[];
  columns: { id: string; name: string; tickets: number }[];
  ticket_count: number;
  /** Tickets added by hand: outside the plan, or every Ticket of a Loop without one. */
  unplanned_tickets: UnplannedTicket[];
  notes: LoopOverviewNote[];
  note_count: number;
  /** The only things that stop work in this Loop; a person writes the list. */
  stops: { lines: string[]; is_default: boolean };
  /** How far work on this Loop goes in the repository; a person writes it. */
  work_instruction: {
    mode: WorkInstructionMode;
    name: string | null;
    text: string;
    is_default: boolean;
  };
  poc_decisions: PocCounts;
  /** One sentence for a worker on where to read further. */
  next_step: string;
}
