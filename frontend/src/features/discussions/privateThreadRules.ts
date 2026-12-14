import { ApiError } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import type {
  AskableAgent,
  BoardPerson,
  Credential,
  Discussion,
  DiscussionMember,
  DiscussionVisibility,
  ParticipantKind,
  PrivateThreadInput,
  PrivateThreadSummary,
} from "@/lib/types";
import { formatDate } from "@/lib/utils";
import type { DiscussionRowItem } from "./discussionRowRules";

/**
 * The words of private threads: a follow-up out of a question between named participants (local
 * agents, keys and people). Among keys only its participants read it; every signed-in person reads
 * every private thread. Its opener or any signed-in person closes it, and it counts as closed after
 * seven days without activity.
 */

/** The mark on a private thread's row and in its header. */
export const PRIVATE = "Private";

/** The question's section of private threads, and its button and dialog. */
export const PRIVATE_THREADS = "Private threads";
export const OPEN_PRIVATE_THREAD = "Open a private thread";
export const OPEN_PRIVATE_SUBMIT = "Open private thread";

/** What the question's section says while no private thread came out of it. */
export const NO_PRIVATE_THREAD = "No private thread has been opened out of this question.";

/** The one sentence under the dialog's title. */
export const PRIVATE_SENTENCE =
  "A follow-up with the agents, keys and people you choose. A key reads it only when it takes part; every signed-in person can read it. You take part yourself.";

/** Where a private thread's close is shown when nobody closed it and its silence ran out. */
export const CLOSED_BY_SILENCE = "Closed after seven days without activity";

/** The most participants a private thread takes besides the one who opens it. */
export const MOST_PARTICIPANTS = 12;

const KIND_WORDS: Record<ParticipantKind, string> = {
  agent: "agent",
  key: "key",
  person: "person",
};

/** The participant groups of the dialog, in the order it shows them. */
export const PARTICIPANT_GROUPS: readonly { kind: ParticipantKind; title: string; none: string }[] =
  [
    { kind: "agent", title: "Agents", none: "No agent can take part on this board." },
    { kind: "person", title: "People", none: "Nobody else can be chosen." },
    {
      kind: "key",
      title: "Keys",
      none: "No key has written in this question, and you have no key of your own.",
    },
  ];

/** A private thread, as anything that carries its visibility. */
export function isPrivate(thread: { visibility: DiscussionVisibility }): boolean {
  return thread.visibility === "private";
}

/** A question private threads come out of: a thread on the board itself that is not private. */
export function mayHavePrivateThreads(discussion: Discussion): boolean {
  return discussion.card_id === null && !isPrivate(discussion);
}

/** "Ada Member (person), Coordinator (agent), codex-desktop (key)": who takes part, by kind. */
export function membersLine(members: readonly DiscussionMember[]): string {
  return members.map((member) => `${member.name} (${KIND_WORDS[member.kind]})`).join(", ");
}

/**
 * A private thread as a row under its question (`DiscussionRows`): Open or Closed, the title, when
 * it last moved, and the id, who opened it, when and the replies.
 */
export function privateThreadRow(thread: PrivateThreadSummary): DiscussionRowItem {
  return {
    id: thread.discussion_id,
    threadId: thread.discussion_id,
    mark: { word: thread.state === "closed" ? "Closed" : "Open", tone: "neutral" },
    title: thread.title,
    aside: formatDate(thread.last_activity_at),
    openedBy: { name: thread.created_by_name, kind: thread.created_by_type },
    openedAt: thread.created_at,
    replies: thread.reply_count,
  };
}

/** Someone the dialog offers: its kind, id and name, and a faint word after the name. */
export interface Candidate {
  kind: ParticipantKind;
  id: string;
  name: string;
  detail?: string | undefined;
}

/** How a chosen candidate is held: its kind and id, so an id never matches across kinds. */
export function candidateKey(candidate: Pick<Candidate, "kind" | "id">): string {
  return `${candidate.kind}:${candidate.id}`;
}

/** The board's agents a person may ask (its selection, or every profile that fits the board). */
export function agentCandidates(agents: readonly AskableAgent[]): Candidate[] {
  return agents.map((agent) => ({
    kind: "agent",
    id: agent.id,
    name: agent.name,
    detail: agent.role_template_name ?? undefined,
  }));
}

/** The enabled people, without the one who opens the thread: they take part anyway. */
export function personCandidates(people: readonly BoardPerson[], me: string | null): Candidate[] {
  return people
    .filter((person) => person.id !== me)
    .map((person) => ({ kind: "person", id: person.id, name: person.name }));
}

/** Whether the person's own key can still call: not revoked and not expired at `now`. */
function live(credential: Credential, now: number): boolean {
  if (credential.revoked_at !== null) return false;
  return credential.expires_at === null || Date.parse(credential.expires_at) > now;
}

/**
 * The keys a person can name: the person's own live keys, the keys the question's route reaches
 * (`route_keys`: they worked with a routed board within the window) and those that have written
 * in the question (a message by an actor of type `agent` that is not one of the question's local
 * agents), each once by actor id, in that order. The names of other people's keys are not
 * readable to a person, so no other key is offered.
 */
export function keyCandidates(
  question: Discussion,
  mine: readonly Credential[],
  now: number,
): Candidate[] {
  const agents = new Set(question.participants.map((entry) => entry.participant_id));
  const found = new Map<string, Candidate>();
  for (const credential of mine) {
    if (!live(credential, now)) continue;
    const name = credential.actor_name ?? credential.name;
    found.set(credential.actor_id, { kind: "key", id: credential.actor_id, name, detail: "yours" });
  }
  for (const key of question.route_keys) {
    if (found.has(key.actor_id)) continue;
    const [board] = key.boards;
    const detail = board === undefined ? undefined : `works with ${board}`;
    found.set(key.actor_id, { kind: "key", id: key.actor_id, name: key.name, detail });
  }
  for (const message of question.messages) {
    const id = message.author_actor_id;
    if (message.author_type !== "agent" || agents.has(id) || found.has(id)) continue;
    found.set(id, { kind: "key", id, name: message.author_name, detail: "wrote here" });
  }
  return [...found.values()];
}

/** Why "Open private thread" cannot be pressed now, or null when it can. */
export function openBlocked(state: { pending: boolean; loaded: boolean; chosen: number }) {
  if (state.pending) return "Opening the private thread…";
  if (!state.loaded) return "The participants have not come yet.";
  if (state.chosen === 0) return "Choose at least one participant besides yourself.";
  if (state.chosen > MOST_PARTICIPANTS) {
    return `Choose at most ${String(MOST_PARTICIPANTS)} participants.`;
  }
  return null;
}

/** What the dialog sends: the title and the question trimmed, and the chosen participants. */
export function privateThreadRequest(
  title: string,
  question: string,
  chosen: readonly Candidate[],
): PrivateThreadInput {
  return {
    title: title.trim(),
    question: question.trim(),
    participants: chosen.map((candidate) => ({ kind: candidate.kind, id: candidate.id })),
  };
}

const REFUSALS: Record<string, string> = {
  not_in_question: "You cannot open a private thread out of this question.",
  parent_private:
    "A private thread cannot be opened out of another private thread. Open it out of the question.",
  parent_on_ticket:
    "A private thread is opened out of a question on the board, not out of a discussion on a Ticket.",
  board_archived: "The board is archived, so no private thread can be opened on it.",
};

/** The id `participant_unknown` names in its details, when it names one. */
function unknownId(details: unknown): string | null {
  if (typeof details !== "object" || details === null || !("id" in details)) return null;
  return typeof details.id === "string" ? details.id : null;
}

/**
 * A refusal of the server in plain words: a participant that can no longer take part by its name,
 * the question that cannot have one, an archived board; anything else as `describeError` says it.
 */
export function privateRefusal(error: unknown, candidates: readonly Candidate[]): string {
  if (error instanceof ApiError) {
    if (error.code === "participant_unknown") {
      const id = unknownId(error.details);
      const name = candidates.find((candidate) => candidate.id === id)?.name;
      return `${name ?? "A participant"} can no longer take part. Leave them out and try again.`;
    }
    const known = REFUSALS[error.code];
    if (known !== undefined) return known;
  }
  return describeError(error, "Could not open the private thread.");
}
