import type { BoardStatus } from "./board";

/**
 * What `GET /api/v1/find` answers: the text as it was read, and what it found across the boards the
 * person may read, in four groups. Every row names its board, because the same key may exist on
 * two boards.
 */

/** How the server read the text: as an id (a key, a UUID or the start of one) or as words. */
export type FindKind = "id" | "words";

/** What a direct hit is. */
export type FindDirectType = "ticket" | "loop" | "poc_decision" | "discussion";

/** The thing an id names, with what the web needs to open it; a field it has no use for is null. */
export interface FindDirectHit {
  type: FindDirectType;
  board_id: string;
  board_name: string;
  loop_id: string | null;
  loop_key: string | null;
  loop_name: string | null;
  card_id: string | null;
  ticket_key: string | null;
  poc_decision_id: string | null;
  poc_key: string | null;
  discussion_id: string | null;
  title: string;
}

/** A board whose name or description holds the text; an archived one is found too. */
export interface FindBoardHit {
  board_id: string;
  board_name: string;
  description: string;
  status: BoardStatus;
}

/** Why a discussion matched: it refers to the Ticket, it is held on it, or its text has the words. */
export type FindDiscussionReason = "refers_to_ticket" | "on_ticket" | "mentions_text";

/** A discussion the text is mentioned in. A board discussion has no Ticket and no Loop. */
export interface FindDiscussionHit {
  board_id: string;
  board_name: string;
  discussion_id: string;
  title: string;
  status: "open" | "closed";
  card_id: string | null;
  ticket_key: string | null;
  loop_id: string | null;
  /** ISO 8601. */
  last_activity_at: string;
  reason: FindDiscussionReason;
}

/** Where in a Ticket the text was found. */
export type FindTicketPlace = "title" | "description" | "comment";

/** Another Ticket the text is mentioned in. */
export interface FindTicketHit {
  board_id: string;
  board_name: string;
  loop_id: string;
  loop_key: string;
  loop_name: string;
  card_id: string;
  ticket_key: string | null;
  title: string;
  found_in: FindTicketPlace;
}

export interface FindResult {
  /** The text as the server read it, trimmed. */
  query: string;
  kind: FindKind;
  direct: FindDirectHit[];
  /** At most eight; `boards_truncated` says more matched. Empty when one board was named. */
  boards: FindBoardHit[];
  boards_truncated: boolean;
  /** At most eight; `discussions_truncated` says more matched. */
  discussions: FindDiscussionHit[];
  discussions_truncated: boolean;
  /** At most eight; `tickets_truncated` says more matched. */
  tickets: FindTicketHit[];
  tickets_truncated: boolean;
  /** How many boards were read. */
  board_count: number;
  /** More boards exist than were read. */
  truncated: boolean;
}
