import { http } from "msw";
import type {
  FindBoardHit,
  FindDirectHit,
  FindDiscussionHit,
  FindResult,
  FindTicketHit,
} from "@/lib/types";
import { apiPath, ok } from "./envelope";

/** An answer of `GET /find` with nothing in it, for `query`. */
export function emptyFind(query: string): FindResult {
  return {
    query,
    kind: "words",
    direct: [],
    boards: [],
    boards_truncated: false,
    discussions: [],
    discussions_truncated: false,
    tickets: [],
    tickets_truncated: false,
    board_count: 2,
    truncated: false,
  };
}

/** A direct hit on a Ticket, with the fields a Ticket has and null for the rest. */
export function directTicket(fields: Partial<FindDirectHit> = {}): FindDirectHit {
  return {
    type: "ticket",
    board_id: "board-1",
    board_name: "Roadmap",
    loop_id: "loop-1",
    loop_key: "GL014",
    loop_name: "Global search",
    card_id: "card-1",
    ticket_key: "GL014-SO03-001",
    poc_decision_id: null,
    poc_key: null,
    discussion_id: null,
    title: "The search field",
    ...fields,
  };
}

export function boardHit(fields: Partial<FindBoardHit> = {}): FindBoardHit {
  return {
    board_id: "board-3",
    board_name: "Search platform",
    description: "Where the search work is planned",
    status: "active",
    ...fields,
  };
}

export function discussionHit(fields: Partial<FindDiscussionHit> = {}): FindDiscussionHit {
  return {
    board_id: "board-1",
    board_name: "Roadmap",
    discussion_id: "thread-1",
    title: "Where does the field go",
    status: "open",
    card_id: null,
    ticket_key: null,
    loop_id: null,
    last_activity_at: "2026-12-01T10:00:00Z",
    reason: "mentions_text",
    ...fields,
  };
}

export function ticketHit(fields: Partial<FindTicketHit> = {}): FindTicketHit {
  return {
    board_id: "board-2",
    board_name: "Operations",
    loop_id: "loop-2",
    loop_key: "OP001",
    loop_name: "Upgrade",
    card_id: "card-2",
    ticket_key: "OP001-SO01-004",
    title: "Point the search at the new route",
    found_in: "description",
    ...fields,
  };
}

/**
 * `GET /find` answered by `answer` for the text in `q`, recording every text asked about and each
 * request, so a test can see what was sent and whether a request was aborted.
 */
export function findHandler(answer: (query: string) => FindResult) {
  const asked: string[] = [];
  const requests: Request[] = [];
  const handler = http.get(apiPath("/find"), ({ request }) => {
    const query = new URL(request.url).searchParams.get("q") ?? "";
    asked.push(query);
    requests.push(request);
    return ok(answer(query));
  });
  return { handler, asked, requests };
}
