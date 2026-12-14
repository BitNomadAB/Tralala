/** Whether a thread is open to every reader or a private follow-up between named participants. */
export type DiscussionVisibility = "open" | "private";

/** Who takes part in a private thread: a local agent, a key or a person. */
export type ParticipantKind = "agent" | "key" | "person";

/** One participant of a private thread, by kind, id and name, and when it joined. */
export interface DiscussionMember {
  kind: ParticipantKind;
  participant_id: string;
  name: string;
  joined_at: string;
}

/**
 * A private thread as the question it came out of lists it: its title, `open` or `closed`
 * (`closed_by_silence` when its seven days without activity ran out), who opened it, its last
 * activity and who takes part.
 */
export interface PrivateThreadSummary {
  discussion_id: string;
  title: string;
  status: string;
  state: "open" | "closed";
  closed_by_silence: boolean;
  created_by_name: string;
  /** Who opened it, by kind. */
  created_by_type: ParticipantKind;
  created_at: string;
  last_activity_at: string;
  /** Messages anyone but the opener wrote, not deleted. */
  reply_count: number;
  participants: DiscussionMember[];
}

/** One participant to name when a private thread is opened: its kind and its id. */
export interface PrivateParticipantInput {
  kind: ParticipantKind;
  id: string;
}

/**
 * `POST .../discussions/{id}/private`: the title, the question as the first message and one to
 * twelve participants besides the one who opens it, who always takes part.
 */
export interface PrivateThreadInput {
  title: string;
  question: string;
  participants: PrivateParticipantInput[];
}

/**
 * A key a routed global question reaches: it worked with one of the routed boards within the
 * window. Its actor id, its name and those boards' names in the route's order.
 */
export interface RouteKey {
  actor_id: string;
  name: string;
  boards: string[];
}
