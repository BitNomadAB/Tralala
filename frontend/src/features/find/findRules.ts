import { rovingIndex } from "@/components/ui/roving";
import { BOARD_STATUS_WORDS } from "@/features/boards/boardStatusWords";
import { ticketPagePath } from "@/features/cards/ticketRules";
import { boardPagePath, discussionAddress } from "@/features/discussions/discussionRules";
import { loopHref } from "@/features/loops/loopNextAction";
import type {
  FindBoardHit,
  FindDirectHit,
  FindDirectType,
  FindDiscussionHit,
  FindDiscussionReason,
  FindResult,
  FindTicketHit,
  FindTicketPlace,
} from "@/lib/types";

/** The fewest characters of trimmed text the field asks the server about. */
export const MIN_FIND_LENGTH = 2;

/** The most characters the server reads; the field takes no more. */
export const MAX_FIND_LENGTH = 200;

/** How long the field waits after the last key press before it asks. */
export const FIND_DELAY_MS = 250;

/** The text the server is asked about, or null while it is too short to ask. */
export function findText(typed: string): string | null {
  const text = typed.trim();
  return text.length >= MIN_FIND_LENGTH ? text.slice(0, MAX_FIND_LENGTH) : null;
}

/** One row of the list: where it leads and what it shows. */
export interface FindRow {
  /** Unique across the groups, so it can be part of an element id. */
  id: string;
  href: string;
  /** The key shown first in bold (a Ticket's, a Loop's, a POC decision's), when there is one. */
  key: string | null;
  title: string;
  /** A word beside the title, such as a board's status when it is not active; null for none. */
  mark: string | null;
  /** Short facts after the title: what it is, its board, why it matched. */
  facts: string[];
  /** A longer line under the title, kept to one line (a board's description); null for none. */
  detail: string | null;
}

export type FindGroupId = "direct" | "boards" | "discussions" | "tickets";

export interface FindGroup {
  id: FindGroupId;
  heading: string;
  /** Said beside the heading when the server cut the group short; null when it did not. */
  cut: string | null;
  rows: FindRow[];
}

export const GROUP_HEADINGS: Record<FindGroupId, string> = {
  direct: "Go to",
  boards: "Boards",
  discussions: "Mentioned in discussions",
  tickets: "Mentioned in other Tickets",
};

const DIRECT_KIND: Record<FindDirectType, string> = {
  ticket: "Ticket",
  loop: "Loop",
  poc_decision: "POC decision",
  discussion: "Discussion",
};

export const REASON_TEXT: Record<FindDiscussionReason, string> = {
  refers_to_ticket: "Refers to the Ticket",
  on_ticket: "On the Ticket",
  mentions_text: "Mentions the text",
};

export const PLACE_TEXT: Record<FindTicketPlace, string> = {
  title: "In the title",
  description: "In the description",
  comment: "In a comment",
};

/** Where a direct hit leads, or null when the answer lacks what the address needs. */
export function directHref(hit: FindDirectHit): string | null {
  const { board_id: board, loop_id: loop } = hit;
  switch (hit.type) {
    case "ticket":
      return loop && hit.card_id
        ? ticketPagePath({ boardId: board, loopId: loop, cardId: hit.card_id })
        : null;
    case "loop":
      return loop ? loopHref(board, loop) : null;
    case "poc_decision":
      // A POC decision has no page of its own: its Loop lists it on the Decisions tab.
      return loop ? loopHref(board, loop, "decisions") : null;
    case "discussion":
      return hit.discussion_id
        ? discussionAddress({
            boardId: board,
            loopId: loop,
            cardId: hit.card_id,
            discussionId: hit.discussion_id,
          })
        : null;
  }
}

function directKey(hit: FindDirectHit): string | null {
  if (hit.type === "ticket") return hit.ticket_key;
  if (hit.type === "loop") return hit.loop_key;
  if (hit.type === "poc_decision") return hit.poc_key;
  return null;
}

function directRows(hits: readonly FindDirectHit[]): FindRow[] {
  return hits.flatMap((hit, index) => {
    const href = directHref(hit);
    if (href === null) return [];
    const row: FindRow = {
      id: `direct-${String(index)}`,
      href,
      key: directKey(hit),
      title: hit.title,
      mark: null,
      facts: [DIRECT_KIND[hit.type], hit.board_name],
      detail: null,
    };
    return [row];
  });
}

function boardRow(hit: FindBoardHit, index: number): FindRow {
  const description = hit.description.trim();
  return {
    id: `board-${String(index)}`,
    href: boardPagePath(hit.board_id),
    key: null,
    title: hit.board_name,
    mark: hit.status === "active" ? null : BOARD_STATUS_WORDS[hit.status],
    facts: [],
    detail: description === "" ? null : description,
  };
}

function discussionRow(hit: FindDiscussionHit, index: number): FindRow {
  return {
    id: `discussion-${String(index)}`,
    href: discussionAddress({
      boardId: hit.board_id,
      loopId: hit.loop_id,
      cardId: hit.card_id,
      discussionId: hit.discussion_id,
    }),
    key: null,
    title: hit.title,
    mark: null,
    facts: [hit.board_name, hit.status === "open" ? "Open" : "Closed", REASON_TEXT[hit.reason]],
    detail: null,
  };
}

function ticketRow(hit: FindTicketHit, index: number): FindRow {
  return {
    id: `ticket-${String(index)}`,
    href: ticketPagePath({ boardId: hit.board_id, loopId: hit.loop_id, cardId: hit.card_id }),
    key: hit.ticket_key,
    title: hit.title,
    mark: null,
    facts: [hit.board_name, PLACE_TEXT[hit.found_in]],
    detail: null,
  };
}

/** The line beside a group the server cut short. */
export function cutText(shown: number): string {
  return `first ${String(shown)} shown`;
}

/** The element id of a row's option, which the field's `aria-activedescendant` names. */
export function optionId(listId: string, row: FindRow): string {
  return `${listId}-${row.id}`;
}

/** The groups the list shows, in order, without the empty ones. */
export function findGroups(result: FindResult): FindGroup[] {
  const groups: FindGroup[] = [
    { id: "direct", heading: GROUP_HEADINGS.direct, cut: null, rows: directRows(result.direct) },
    {
      id: "boards",
      heading: GROUP_HEADINGS.boards,
      cut: result.boards_truncated ? cutText(result.boards.length) : null,
      rows: result.boards.map(boardRow),
    },
    {
      id: "discussions",
      heading: GROUP_HEADINGS.discussions,
      cut: result.discussions_truncated ? cutText(result.discussions.length) : null,
      rows: result.discussions.map(discussionRow),
    },
    {
      id: "tickets",
      heading: GROUP_HEADINGS.tickets,
      cut: result.tickets_truncated ? cutText(result.tickets.length) : null,
      rows: result.tickets.map(ticketRow),
    },
  ];
  return groups.filter((group) => group.rows.length > 0);
}

/** Every row of the groups in the order the arrow keys walk them. */
export function allRows(groups: readonly FindGroup[]): FindRow[] {
  return groups.flatMap((group) => group.rows);
}

/** The line under the list when more boards exist than were read; null when all were. */
export function boardsText(result: FindResult): string | null {
  if (!result.truncated) return null;
  const boards = result.board_count === 1 ? "board was" : "boards were";
  return `Only the first ${String(result.board_count)} ${boards} searched.`;
}

/** What a screen reader hears when the answer arrives. */
export function resultAnnouncement(count: number): string {
  if (count === 0) return "No match";
  return count === 1 ? "1 result" : `${String(count)} results`;
}

/**
 * The row the highlight moves to on an arrow key, over all groups: Down and Up step and stop at the
 * ends, as a listbox does (`rovingIndex`). Home and End stay the text's, so they move nothing here.
 * Null for a key that does not move it, or when there are no rows.
 */
export function nextActive(key: string, current: number, count: number): number | null {
  if (key !== "ArrowDown" && key !== "ArrowUp") return null;
  return rovingIndex(key, current, count, "vertical");
}
