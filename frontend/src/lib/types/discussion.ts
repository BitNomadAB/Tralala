import type { DiscussionRoles, DiscussionRoute, DiscussionRouting } from "./discussionRoute";
import type {
  DiscussionMember,
  DiscussionVisibility,
  ParticipantKind,
  PrivateThreadSummary,
  RouteKey,
} from "./privateThread";

export interface DiscussionParticipant {
  id: string;
  participant_id: string;
  participant_type: string;
  display_name: string;
  role_template_name: string | null;
  role_source: string;
  system_prompt_sha256: string;
  snapshot_at: string;
}

/** A participant's position on the thread's goal: the analysis brief's verdict set. */
export type DiscussionPosition = "yes" | "yes_with_conditions" | "no" | "unclear";

/**
 * A participant's answer in the standard (version 1), stored beside its prose. `format` says how it
 * was read: at once, after one repair, or never (then it is prose with the position `unclear`).
 */
export interface DiscussionAnswer {
  version: number;
  format: "structured" | "repaired" | "prose";
  position: DiscussionPosition;
  recommendation: string;
  pros: string[];
  cons: string[];
  conditions: string[];
  open_questions: string[];
  confidence: "high" | "medium" | "low" | null;
  problem: string | null;
}

/** One participant's latest answer: where it stands and what it recommends. */
export interface DiscussionStance {
  participant_id: string;
  participant: string;
  position: DiscussionPosition;
  recommendation: string;
  confidence: string | null;
  format: string;
  message_id: string;
  round_number: number;
}

/** A condition or an open question, with the participants who named it. */
export interface DiscussionPoint {
  text: string;
  participants: string[];
}

/** Decision support Tralala computes after a round; its verdict is a suggestion, never a decision. */
export interface DiscussionSynthesis {
  version: number;
  kind: "decision_support";
  written_by: string;
  round_id?: string | null;
  round_number: number;
  thread_round: number;
  suggestion: { verdict: DiscussionPosition; reason: string };
  counts: Record<string, number>;
  go: DiscussionStance[];
  stop: DiscussionStance[];
  unclear: DiscussionStance[];
  conditions: DiscussionPoint[];
  open_questions: DiscussionPoint[];
  missing: string[];
}

export interface DiscussionMessage {
  id: string;
  parent_message_id: string | null;
  author_actor_id: string;
  author_type: string;
  author_name: string;
  author_role: string | null;
  content: string;
  human_content?: string | null;
  status: string;
  model: string | null;
  round_number: number;
  created_at: string;
  /** When the message was last edited; null (or absent) while it never was. */
  edited_at?: string | null;
  /** A participant's structured answer; null for a person's message and an older answer. */
  answer?: DiscussionAnswer | null;
  /** Written while the thread was closed: a comment after the close, which no agent answers. */
  after_closed: boolean;
  /** The Ticket on the board the message points at, or null. */
  ref_ticket: DiscussionTicketRef | null;
  /** An organisation role's guidance and checked route on a global thread; null otherwise. */
  routing?: DiscussionRouting | null;
}

/** A Ticket a message points at: its id, key, title and the Loop that holds it. */
export interface DiscussionTicketRef {
  card_id: string;
  ticket_key: string | null;
  title: string;
  loop_id: string;
}

/** What marking a thread read answers: when the reader last read it. */
export interface DiscussionReadMarker {
  discussion_id: string;
  actor_id: string;
  last_read_at: string;
}

/** Which threads a board's list holds: on the board itself, or on its Tickets. */
export type DiscussionScope = "board" | "ticket";

/** `open` is every status but closed; `closed` only the closed threads. */
export type DiscussionOpenState = "open" | "closed";

/**
 * One page of a board's threads (`GET /boards/{id}/discussions`): at most the limit asked, and
 * `total`, every thread the same filters find for the reader.
 */
export interface ThreadPage {
  items: Discussion[];
  total: number;
}

/** The filters of a board's list of discussions; each one left out filters nothing. */
export interface DiscussionFilters {
  scope?: DiscussionScope | undefined;
  state?: DiscussionOpenState | undefined;
  status?: string | undefined;
  card_id?: string | undefined;
  limit?: number | undefined;
}

/** How a thread's rounds run: by hand, a round table, or on their own. */
export type DiscussionMode = "manual" | "roundtable" | "autonomous";

/** What opening a thread sends, whether on a Ticket or on the board. */
interface DiscussionOpening {
  goal: string;
  mode?: DiscussionMode;
  participant_ids?: string[];
  max_rounds?: number;
}

/** A thread on a Ticket, named after it unless it has a title of its own. */
export interface TicketDiscussionInput extends DiscussionOpening {
  card_id: string;
  title?: string;
}

/** A thread on the board itself: no Ticket to be named after, so it needs its title. */
export interface BoardDiscussionInput extends DiscussionOpening {
  title: string;
}

/** A person's decision on a discussion, as the review endpoint takes it. */
export type DiscussionReviewDecision = "approve" | "veto" | "rework";

/** What a person does with a running round: pause it, go on, or stop it. */
export type DiscussionRunAction = "pause" | "resume" | "stop";

export interface DiscussionRound {
  id: string;
  run_id: string;
  round_number: number;
  status: string;
  answers: number;
  failures: number;
  repeats: number;
  tokens_used: number;
  elapsed_ms: number;
  created_at: string;
  finished_at: string;
  synthesis?: DiscussionSynthesis | null;
}

export interface DiscussionRun {
  id: string;
  discussion_id: string;
  status: string;
  autonomy: boolean;
  rounds_requested: number;
  rounds_completed: number;
  token_budget: number | null;
  tokens_used: number;
  time_budget_seconds: number | null;
  elapsed_ms: number;
  stop_reason: string | null;
  error: string | null;
  started_by_name: string;
  created_at: string;
  started_at: string;
  finished_at: string | null;
  rounds: DiscussionRound[];
}

export interface DiscussionRunSummary {
  discussion_id: string;
  run_id: string;
  status: string;
  thread_status: string;
  run_state: string;
  run_status: string;
  rounds_requested: number;
  rounds_completed: number;
  round_number: number;
  tokens_used: number;
  elapsed_ms: number;
  stop_reason: string | null;
  answers: number;
  round_status: string | null;
  votes: { participant_id: string; position: string }[];
  failures: { agent: string; error: string }[];
  pending: boolean;
  run: DiscussionRun;
}

/**
 * One stored event of a discussion, as the event history replays it: what the run engine wrote
 * (a run started or finished, an agent started, answered or failed, a round completed). The
 * payload is the engine's JSON and is read field by field.
 */
export interface DiscussionEvent {
  seq: number;
  id: string;
  discussion_id: string;
  type: string;
  payload: Record<string, unknown>;
  actor_id: string | null;
  actor_type: string | null;
  actor_name: string | null;
  created_at: string;
}

/** Who wrote a thread's newest reply: a name and an actor type (`user`, `agent`, `service`). */
export interface DiscussionReplyAuthor {
  name: string;
  type: string;
}

/** Who an inbox row waits for: the person's decision, the agents talking, or nobody (decided). */
export type DiscussionWaitsFor = "your_decision" | "agents" | "nobody";

/** One thread in the Discussions inbox, on any board the person may read. */
export interface DiscussionInboxRow {
  discussion_id: string;
  board_id: string;
  board_name: string;
  loop_id: string | null;
  loop_key: string | null;
  loop_name: string | null;
  card_id: string | null;
  ticket_key: string | null;
  card_title: string | null;
  /** The thread's title, a few plain words for people. */
  title: string;
  /** The question the person asked (the thread's goal), whole. */
  question: string;
  status: string;
  /** `private` for a follow-up between named participants, out of `parent_discussion_id`. */
  visibility: DiscussionVisibility;
  parent_discussion_id: string | null;
  run_state: string;
  /** The newest round's suggested verdict; null before a round. */
  verdict: string | null;
  /** For going ahead, against, cannot tell, not answered, after the newest round. */
  counts: { go: number; stop: number; unclear: number; missing: number };
  participant_count: number;
  /** Messages anyone but the opener wrote (an agent's answer too), not deleted. */
  reply_count: number;
  /** Who wrote the newest of them; null before any. */
  last_reply_by: DiscussionReplyAuthor | null;
  round_count: number;
  max_rounds: number;
  asked_by_name: string;
  /** Who opened it, by kind. */
  asked_by_type: ParticipantKind;
  /** When it was opened. */
  created_at: string;
  last_activity_at: string;
  decided_by_name: string | null;
  waits_for: DiscussionWaitsFor;
  /** Something in the thread is new for the reader since they last opened it. */
  unread: boolean;
  /** The reader opened the thread. */
  opened_by_me: boolean;
}

/** At most 200 rows, decision first, then talking, then decided; `total` counts them all. */
export interface DiscussionInbox {
  items: DiscussionInboxRow[];
  total: number;
}

/** A position a participant took in a round, with why. */
export interface DiscussionVote {
  participant_id: string;
  display_name: string | null;
  position: string;
  justification: string;
  round_number: number;
  created_at: string;
}

export interface Discussion {
  id: string;
  /** The Ticket the thread is about; null for a discussion on the board itself. */
  card_id: string | null;
  card_title: string | null;
  ticket_key: string | null;
  loop_id: string | null;
  loop_key: string | null;
  loop_name: string | null;
  title: string;
  goal: string;
  human_goal?: string | null;
  mode: string;
  status: string;
  run_state: string;
  created_by_name: string;
  /** Who opened it, by kind (`person` or `key`; `agent` for a local agent). */
  created_by_type: ParticipantKind;
  max_rounds: number;
  round_count: number;
  tokens_used: number;
  elapsed_ms: number;
  created_at: string;
  updated_at: string;
  last_activity_at: string;
  participant_count: number;
  message_count: number;
  /** Messages anyone but the opener wrote (an agent's answer too), not deleted. */
  reply_count: number;
  /** Who wrote the newest of them; null before any. */
  last_reply_by: DiscussionReplyAuthor | null;
  /** When the opener closed the thread; null while it is open. */
  closed_at: string | null;
  /** Who closed it (`person`, `key` or `agent`); null while open and when closed by silence. */
  closed_by_type: string | null;
  /** `closed` for a closed thread, a private one whose seven days without activity ran out too. */
  state: DiscussionOpenState;
  /** A private thread that counts as closed after seven days without activity. */
  closed_by_silence: boolean;
  /** `private` for a follow-up between named participants, out of `parent_discussion_id`. */
  visibility: DiscussionVisibility;
  /** The question a private thread came out of; null for any other thread. */
  parent_discussion_id: string | null;
  /** Who takes part in a private thread, every kind; empty for any other thread. */
  members: DiscussionMember[];
  /** In a question's detail: the private threads opened out of it. */
  private_threads: PrivateThreadSummary[];
  /** The title of the question a private thread came out of; null for any other thread. */
  parent_title: string | null;
  /** In a routed global question's detail, for a signed-in person: the keys its route reaches. */
  route_keys: RouteKey[];
  /** Something in the thread is new for the signed-in reader. */
  unread: boolean;
  /** The signed-in reader opened the thread, so only they may close it. */
  opened_by_me: boolean;
  /** Who recorded the newest decision (approve, veto, rework); null before any. */
  decided_by_name?: string | null;
  participants: DiscussionParticipant[];
  messages: DiscussionMessage[];
  active_run?: DiscussionRun | null;
  runs: DiscussionRun[];
  /** Set on a message response: started, already_running, thread_closed or no_participants. */
  auto_run?: string | null;
  /** The newest round's decision support; null before the first round. */
  synthesis?: DiscussionSynthesis | null;
  /** Each participant's current position, derived from its latest structured answer. */
  positions: DiscussionStance[];
  /** Every position a participant took, in the order they took them. */
  votes: DiscussionVote[];
  /** A global thread's: where the organisation's roles stand. Null on any other board. */
  roles: DiscussionRoles | null;
  /** A global thread's: where it is routed. Null on any other board. */
  route: DiscussionRoute | null;
}
