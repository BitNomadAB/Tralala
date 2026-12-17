import type { Label, Priority } from "./board";
import type { Confirmation, LoopBlocker } from "./loop";
import type { TicketState, WaitingFor, Workplace } from "./work";

/**
 * The face for people: what a person reads of a Ticket by default. The server holds every writer
 * to its template (`services/ticket_face.py`); `faceLimits.ts` mirrors the limits for the counters.
 */
export interface TicketFace {
  /** At most 20 words: what the Ticket means (the card's own `summary`). */
  summary: string;
  /** At most three sentences: why it is needed. */
  why: string;
  /** At most three sentences: what happens if we skip it. */
  if_skipped: string;
  /** At most three points for. */
  pros: string[];
  /** At most three points against. */
  cons: string[];
  /** One to five concrete steps. */
  steps: string[];
}

/**
 * A Ticket's open return: a person sent the work back from the Loop's review column with this
 * reason, and it was not completed since (`POST .../cards/{id}/return`).
 */
export interface TicketReturn {
  /** The person's own words; plain text, never Markdown. */
  reason: string;
  actor_name: string;
  created_at: string;
}

export interface Card {
  id: string;
  board_id: string;
  loop_id: string;
  list_id: string;
  title: string;
  description: string;
  /** What the Ticket is about in a sentence or two; empty when nobody has written one. */
  summary: string;
  summary_source: "" | "plan" | "person" | "agent";
  /** The title or description changed after the summary was written. */
  summary_stale: boolean;
  /** The face for people; null for a Ticket written without one. */
  face: TicketFace | null;
  position: number;
  priority: Priority;
  due_at: string | null;
  completed_at: string | null;
  /** Who owns the Ticket: a person's or an agent's actor id; null when nobody does. */
  assignee_actor_id: string | null;
  assignee_type: string | null;
  assignee_name: string | null;
  assigned_at: string | null;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  version: number;
  labels: Label[];
  checklist_total: number;
  checklist_completed: number;
  comment_count: number;
  ticket_key: string | null;
  kind: "ticket" | "qa" | "manual";
  phase_number: number | null;
  required_actor: "any" | "human";
  execution_mode: "normal" | "pre_phase_gate";
  human_action_required: boolean;
  human_action_reason: string;
  human_instructions: string;
  human_confirmed_at: string | null;
  acceptance_criteria: string[];
  expected_evidence: string[];
  ready: boolean;
  blockers: LoopBlocker[];
  /**
   * Held up only by persons' tasks not confirmed yet (`confirmations`): open, it can be worked and
   * completed; completed, it is done, awaiting their confirmation.
   */
  awaiting_confirmation: boolean;
  confirmations: Confirmation[];
  downstream_phase_numbers: number[];
  plan_item_id: string | null;
  workplace: Workplace;
  waiting_for: WaitingFor;
  /** Why it waits; empty when it waits for nothing. */
  waiting_reason: string;
  waiting_set_at: string | null;
  /** The actor id of whoever set the wait. */
  waiting_set_by: string | null;
  /** The line of the Loop's stop list the wait names; null for none. */
  waiting_stop: string | null;
  /** Null on a completed Ticket. */
  state: TicketState | null;
  /** It needs input, or it is ready and the task itself is a person's. */
  needs_person: boolean;
  /**
   * When a key (an API token) took the Ticket and has not reported on it since (a comment, a wait
   * or a completion): the earliest such key's first move. Derived on every read; null otherwise.
   */
  unreported_since: string | null;
  /** The open return; null for a Ticket never sent back, or completed again since. */
  returned: TicketReturn | null;
  /** It takes no change: its board is not in use, or its Loop is completed, cancelled or archived. */
  read_only: boolean;
  /** It takes a comment: its board is in use, whatever its Loop's state. */
  can_comment: boolean;
}

export interface ChecklistItem {
  id: string;
  checklist_id: string;
  text: string;
  completed: boolean;
  position: number;
}

export interface Checklist {
  id: string;
  card_id: string;
  title: string;
  position: number;
  items: ChecklistItem[];
}

export interface Comment {
  id: string;
  card_id: string;
  actor_id: string;
  actor_name: string | null;
  actor_type: string | null;
  content: string;
  human_content?: string | null;
  created_at: string;
  updated_at: string;
  /** Written (or last edited) after the Ticket's Loop was completed: not in the Loop's history. */
  after_loop_completed: boolean;
}

export type MentionStatus = "queued" | "running" | "completed" | "failed";

export interface MentionJob {
  id: string;
  card_id: string;
  comment_id: string;
  agent_id: string;
  agent_name: string;
  status: MentionStatus;
  attempts: number;
  /** Why a failed job failed, as a class (`error_status`, `timed_out`, ...), never the provider's
   * own words; `error_reason` is the plain sentence a person reads for it. */
  error: string | null;
  error_reason: string | null;
  response_comment_id: string | null;
  tokens_used: number;
  role_template_id: string | null;
  role_template_name: string | null;
  role_source: string | null;
  system_prompt_sha256: string | null;
  requested_by_actor_id: string;
  requested_by_type: string;
  requested_by_name: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  can_retry: boolean;
}

/** What a Loop's Tickets are listed by; each one left out filters nothing. */
export interface TicketListFilters {
  list_id?: string | undefined;
  limit?: number;
  /** Only completed Tickets (true) or only those that are not (false). */
  completed?: boolean;
  include_archived?: boolean;
}

/** What a Loop's Tickets are searched by; each one left out filters nothing. */
export interface TicketSearchFilters {
  q?: string | undefined;
  label?: string | undefined;
  priority?: Priority | undefined;
  /** Only overdue Tickets; left out, overdue or not. */
  overdue?: true | undefined;
  /** Only completed Tickets (true) or only those that are not (false). */
  completed?: boolean;
  include_archived?: boolean;
  limit?: number;
}

/** A new Ticket in a column of the Loop. */
export interface NewCard {
  readonly list_id: string;
  readonly title: string;
  readonly description?: string;
  readonly priority?: Priority;
  readonly due_at?: string | null;
  readonly labels?: string[];
}

/** A Ticket read on its own, which always asks for its checklists and comments. */
export interface CardDetail extends Card {
  checklists: Checklist[];
  comments: Comment[];
}

export interface ActivityEntry {
  id: string;
  actor_id: string;
  actor_type: "user" | "agent" | "service";
  action: string;
  entity_type: string;
  entity_id: string;
  request_id: string | null;
  timestamp: string;
  changes: Record<string, unknown>;
}
