/**
 * A board's reference material: the board's own guidance to every agent that works on it, kept as
 * revisions whose text never changes. A signed-in person's text is `current` at once; a key's text
 * is `proposed` until a person approves it (it becomes `current`) or rejects it.
 */
export type ReferenceStatus = "current" | "proposed" | "rejected" | "superseded";

/** One revision as `GET /boards/{id}/reference-material` answers it. */
export interface ReferenceRevision {
  id: string;
  revision_number: number;
  content: string;
  content_hash: string;
  status: ReferenceStatus;
  author_actor_id: string;
  author_type: string;
  author_name: string;
  created_at: string;
  decided_by_name: string | null;
  decided_at: string | null;
  /** On a proposal, the current revision it was written over; null for none. */
  base_revision_id: string | null;
}

/** The revision the agents get and the proposal that waits for a person, each null without one. */
export interface ReferenceMaterial {
  board_id: string;
  current: ReferenceRevision | null;
  pending: ReferenceRevision | null;
  max_characters: number;
}

/** The material after a write, with the revision the write stored. */
export interface ReferenceWritten extends ReferenceMaterial {
  written: ReferenceRevision;
}

/** A board in use whose material has a proposal waiting for a person's decision. */
export interface WaitingReferenceProposal {
  board_id: string;
  board_name: string;
  revision_id: string;
  revision_number: number;
  author_name: string;
  author_type: string;
  created_at: string;
}

/** `GET /reference-material/proposals`: one row a board; none for a key, which decides nothing. */
export interface WaitingReferenceProposals {
  items: WaitingReferenceProposal[];
  total: number;
}
