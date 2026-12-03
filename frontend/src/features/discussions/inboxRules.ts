import type { MarkTone } from "@/components/ui/chip";
import { loopPagePath } from "@/features/cards/ticketRules";
import type { Discussion, DiscussionInboxRow, DiscussionWaitsFor } from "@/lib/types";
import { formatDate } from "@/lib/utils";
import {
  answersWord,
  by,
  countText,
  discussionAddress,
  discussionPagePath,
  isTalking,
  positionLabel,
  positionTone,
  stateOf,
} from "./discussionRules";

/**
 * The words of the lists of discussions: the Discussions inbox, the dashboard's discussion rows
 * and a Ticket's Discussions tab (the sections, the mark, the text at the right, the meta line
 * and where a row leads), and of asking the agents from a Ticket. Split from
 * `discussionRules.ts`, which holds the words of one discussion.
 */

/** The inbox's sections in order, each with its heading and what it says while empty. */
export const INBOX_GROUPS: readonly {
  waitsFor: DiscussionWaitsFor;
  title: string;
  empty: string;
}[] = [
  {
    waitsFor: "your_decision",
    title: "Waits for your decision",
    empty: "Nothing waits for your decision.",
  },
  { waitsFor: "agents", title: "Agents are talking", empty: "No agents are talking now." },
  { waitsFor: "nobody", title: "Decided", empty: "Nothing decided yet." },
];

/** An inbox row's id, unique across the boards it lists. */
export function inboxRowId(row: DiscussionInboxRow): string {
  return `${row.board_id}/${row.discussion_id}`;
}

/** Each row's section, by row id: what the inbox holds while focus is in its lists. */
export type HeldSections = ReadonlyMap<string, DiscussionWaitsFor>;

/** Where every row stands now, to hold while focus is in the lists. */
export function inboxSections(rows: readonly DiscussionInboxRow[]): HeldSections {
  return new Map(rows.map((row) => [inboxRowId(row), row.waits_for]));
}

/**
 * The section a row is listed in: where it stands, or while `held` is given, where it stood when
 * focus came into the lists, so a refetch never moves the link under the keyboard to another
 * list (WCAG 2.4.3). A row that came in since goes where it stands; its text is always current.
 */
export function inboxSection(
  row: DiscussionInboxRow,
  held: HeldSections | null,
): DiscussionWaitsFor {
  return held?.get(inboxRowId(row)) ?? row.waits_for;
}

/**
 * The mark in front of an inbox row: the round while the agents talk ("Round 2 of 3"), the
 * suggested verdict once there is one, else the answers anyone but the opener wrote ("1 answer
 * from codex-desktop"), and "No answer yet" while nobody but the opener wrote.
 */
export function inboxMark(row: DiscussionInboxRow): { word: string; tone: MarkTone } {
  if (row.waits_for === "agents") {
    const round = Math.min(row.round_count + 1, row.max_rounds);
    return { word: `Round ${String(round)} of ${String(row.max_rounds)}`, tone: "neutral" };
  }
  if (row.verdict) return { word: positionLabel(row.verdict), tone: positionTone(row.verdict) };
  return { word: answersWord(row), tone: "neutral" };
}

const DECIDED: Record<string, string> = {
  approved: "Approved",
  vetoed: "Vetoed",
  rework_requested: "Rework requested",
};

/**
 * The text at the right of an inbox row: when the thread last moved, "Answering now" while the
 * agents answer, and the decision with who took it ("Vetoed by Mike · Nov 7, 2026"), or Closed.
 */
export function inboxAside(row: DiscussionInboxRow): string {
  const when = formatDate(row.last_activity_at);
  if (row.waits_for === "agents") {
    return row.run_state === "paused" ? `Paused · ${when}` : "Answering now";
  }
  if (row.status === "closed") return `Closed · ${when}`;
  if (row.waits_for === "nobody") {
    return `${by(DECIDED[row.status] ?? "Decided", row.decided_by_name)} · ${when}`;
  }
  return when;
}

/**
 * The line under an inbox row: "SES-1-PH01-001 · Session expiry · Platform · 3 agents · 2 for ·
 * 1 against · round 2 of 4". A side nobody took is left out.
 */
export function inboxMeta(row: DiscussionInboxRow): string {
  const parts = [row.ticket_key, row.loop_name, row.board_name].filter((part): part is string =>
    Boolean(part),
  );
  parts.push(countText(row.participant_count, "agent"));
  if (row.counts.go > 0) parts.push(`${String(row.counts.go)} for`);
  if (row.counts.stop > 0) parts.push(`${String(row.counts.stop)} against`);
  if (row.counts.unclear > 0) parts.push(`${String(row.counts.unclear)} cannot tell`);
  parts.push(
    row.round_count === 0
      ? "no round yet"
      : `round ${String(row.round_count)} of ${String(row.max_rounds)}`,
  );
  return parts.join(" · ");
}

/** Where an inbox row leads: the discussion as a page of its Ticket, else of its board. */
export function inboxPath(row: DiscussionInboxRow): string {
  return discussionAddress(row.board_id, row.loop_id, row.card_id, row.discussion_id);
}

/** The mark on a row with something new for the reader, read as part of the link's name. */
export const UNREAD = "Unread";

/** What the dashboard's "Waits for you" says on a discussion row. */
export const WAITS_ON_DISCUSSION = "Waits for your decision on a discussion";

/**
 * Who a Ticket's discussion waits for, as the inbox groups it: the agents while a run is running
 * or paused, nobody once it is decided, cancelled or closed, otherwise the person (also before a
 * round).
 */
export function discussionWaitsFor(discussion: Discussion): DiscussionWaitsFor {
  if (isTalking(discussion)) return "agents";
  if (
    DECIDED[discussion.status] !== undefined ||
    ["cancelled", "closed"].includes(discussion.status)
  ) {
    return "nobody";
  }
  return "your_decision";
}

const WAIT_ORDER: Record<DiscussionWaitsFor, number> = { your_decision: 0, agents: 1, nobody: 2 };

/**
 * A Ticket's discussions as its tab lists them: those that wait for a decision first, then those
 * the agents are answering, then the decided ones, each newest activity first.
 */
export function ticketDiscussionsInOrder(discussions: readonly Discussion[]): Discussion[] {
  const time = (discussion: Discussion) => Date.parse(discussion.last_activity_at) || 0;
  return [...discussions].sort(
    (a, b) =>
      WAIT_ORDER[discussionWaitsFor(a)] - WAIT_ORDER[discussionWaitsFor(b)] || time(b) - time(a),
  );
}

/**
 * The mark in front of a row of a Ticket's Discussions tab: Closed, the state while the agents
 * answer ("Agents are answering", "Paused"), the suggested verdict once there is one, else the
 * answers anyone but the opener wrote ("2 answers, latest from Grace"), "No answer yet" while
 * nobody but the opener wrote.
 */
export function ticketDiscussionMark(discussion: Discussion): { word: string; tone: MarkTone } {
  if (discussion.status === "closed") return { word: "Closed", tone: "neutral" };
  if (isTalking(discussion)) {
    const state = stateOf(discussion);
    return { word: state.word, tone: state.tone };
  }
  const verdict = discussion.synthesis?.suggestion.verdict;
  if (verdict) return { word: positionLabel(verdict), tone: positionTone(verdict) };
  return { word: answersWord(discussion), tone: "neutral" };
}

/**
 * The text at the right of a row of a Ticket's Discussions tab: "Waits for your decision", who
 * it waits for while the agents talk, or the decision with who took it ("Vetoed by Mike").
 */
export function ticketDiscussionAside(discussion: Discussion): string {
  if (discussion.status === "cancelled") return "Cancelled";
  if (discussion.status === "closed") return "Closed";
  const waits = discussionWaitsFor(discussion);
  if (waits === "agents") {
    return discussion.run_state === "paused" ? "Waits for you to resume" : "Waits for the agents";
  }
  if (waits === "nobody") {
    return by(DECIDED[discussion.status] ?? "Decided", discussion.decided_by_name);
  }
  return "Waits for your decision";
}

/**
 * The line under a row of a Ticket's Discussions tab: "3 agents · 2 for · 1 against · round 2 of
 * 4 · asked by Mike · Nov 8, 2026". A side nobody took is left out.
 */
export function ticketDiscussionMeta(discussion: Discussion): string {
  const parts = [countText(discussion.participant_count, "agent")];
  const synthesis = discussion.synthesis;
  if (synthesis) {
    if (synthesis.go.length > 0) parts.push(`${String(synthesis.go.length)} for`);
    if (synthesis.stop.length > 0) parts.push(`${String(synthesis.stop.length)} against`);
    if (synthesis.unclear.length > 0) {
      parts.push(`${String(synthesis.unclear.length)} cannot tell`);
    }
  }
  parts.push(
    discussion.round_count === 0
      ? "no round yet"
      : `round ${String(discussion.round_count)} of ${String(discussion.max_rounds)}`,
  );
  parts.push(`asked by ${discussion.created_by_name}`, formatDate(discussion.created_at));
  return parts.join(" · ");
}

/**
 * Where a row of a Ticket's Discussions tab leads: over the Kanban the Ticket's dialog shows it
 * (`?card=` and `?discussion=`); on the Ticket's page, the discussion as a page of its Ticket.
 */
export function ticketDiscussionPath(
  host: "modal" | "page",
  boardId: string,
  loopId: string,
  cardId: string,
  discussionId: string,
): string {
  if (host === "page") return discussionPagePath(boardId, loopId, cardId, discussionId);
  const query = new URLSearchParams({ card: cardId, discussion: discussionId });
  return `${loopPagePath(boardId, loopId)}?${query.toString()}`;
}

/** What a Ticket's Discussions tab says while it has none; on a read-only Ticket, the short form. */
export function noTicketDiscussion(readOnly: boolean): string {
  return readOnly ? "No discussion yet." : "No discussion yet. Ask the agents what they think.";
}

/** Why Ask (or Start discussion) waits while the agents it asks have not come. */
export const AGENTS_NOT_YET = "The agents have not come yet.";

/** What "Ask the agents" says on a board where no agent can answer (the service's sentence). */
export const NO_ASKABLE_AGENT =
  "No agent can answer on this board. Add one in Settings → Agents and select it on the board.";

/** The most agents one discussion may ask (the server's limit). */
export const MOST_ASKED = 12;

/** Why "Ask" cannot be pressed on a board where no agent can answer, beside the full sentence. */
export const NO_AGENT_TO_ASK = "No agent can answer on this board";

/** Why "Ask" cannot be pressed yet, or null when it can. */
export function askBlocked(question: string, selected: number, agents: number): string | null {
  if (agents === 0) return NO_AGENT_TO_ASK;
  if (question.trim() === "") return "Write the question first";
  if (selected === 0) return "Choose at least one agent";
  if (selected > MOST_ASKED) return `Choose at most ${String(MOST_ASKED)} agents`;
  return null;
}

/** The question's first 80 characters, as the thread's title (the server derives none from it). */
export function askTitle(question: string): string {
  const flat = question.replace(/\s+/g, " ").trim();
  return flat.length <= 80 ? flat : `${flat.slice(0, 79).trimEnd()}…`;
}

/** What "Ask" creates: a roundtable on the Ticket with the chosen agents and the default cap. */
export function askRequest(cardId: string, question: string, participantIds: readonly string[]) {
  return {
    card_id: cardId,
    title: askTitle(question),
    goal: question.trim(),
    mode: "roundtable",
    participant_ids: [...participantIds],
  };
}

/** The toast when the discussion was opened but its first round could not start. */
export const ASK_NOT_STARTED = "The agents could not start answering";

/** The one sentence under "Ask the agents". */
export const ASK_SENTENCE =
  "Ask one thing. The agents you choose answer in one round, and you decide what follows.";
