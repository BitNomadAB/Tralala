import { http } from "msw";
import type {
  Board,
  DiscussionInboxRow,
  Loop,
  LoopSummary,
  WaitingReferenceProposal,
} from "@/lib/types";
import { apiPath, ok, requestPath } from "./envelope";
import { LOOP, NOW } from "./loops";
import { serverAction, waitingAnswer } from "./waitingLoops";

/** A board as `GET /boards` lists it; `extra` replaces any field. */
export function board(id: string, name: string, extra: Partial<Board> = {}): Board {
  return {
    id,
    name,
    description: "",
    status: "active",
    workflow_mode: "strict",
    default_execution_policy: "analysis_gate",
    created_at: NOW,
    updated_at: NOW,
    archived_at: null,
    schema_version: 21,
    schema_revision: null,
    loop_count: 0,
    list_count: 0,
    card_count: 0,
    repository_ids: [],
    agent_ids: [],
    repository_paths: {},
    is_global: false,
    ...extra,
  };
}

/** A Loop of a board's list; `extra` replaces any field. */
export function loop(id: string, name: string, extra: Partial<Loop> = {}): Loop {
  return { ...LOOP, id, name, key: `K-${id}`, ...extra };
}

/**
 * A Loop summary as `GET /boards/{id}/loop-summaries` gives it: by default a draft without Info,
 * with no Tickets and so not without a plan, waiting for a person. `extra.tickets` merges into the
 * counts. `person_action` is what the server's rule gives the rest (`serverAction`) unless `extra`
 * names it; no quick close is open unless `extra.can_quick_close` says so.
 */
export function summary(
  id: string,
  name: string,
  extra: Partial<Omit<LoopSummary, "tickets">> & { tickets?: Partial<LoopSummary["tickets"]> } = {},
): LoopSummary {
  const { tickets, ...rest } = extra;
  const built: LoopSummary = {
    id,
    key: `K-${id}`,
    name,
    goal: "",
    stage: "draft",
    execution_policy: "gated",
    without_plan: false,
    next: "Write the Loop's Info: what should change and why.",
    waiting_on: "person",
    person_action: null,
    can_quick_close: false,
    execution_allowed: false,
    documents: {
      info: "empty",
      analysis_ai: "empty",
      analysis: "empty",
      roadmap_ai: "empty",
      roadmap: "empty",
    },
    poc_decisions: { open: 0, built_on_open: 0, missing_open: 0, due: 0, answered: 0 },
    ...rest,
    tickets: {
      ready: 0,
      needs_input: 0,
      blocked: 0,
      not_done: 0,
      completed: 0,
      total: 0,
      needs_person: 0,
      awaiting_confirmation: 0,
      by_column: {},
      ...tickets,
    },
  };
  return "person_action" in extra ? built : { ...built, person_action: serverAction(built) };
}

/**
 * The dashboard's network: `GET /boards` answers `boards` (any filter), each board's summaries
 * answer `summaries[board id]`, `GET /loops/waiting` answers what the server's rule makes of them
 * (`waitingAnswer`, with the `unreadable` boards named), the discussion inbox answers
 * `discussions` and the proposals for the reference material that wait answer `proposals`.
 * `state.requests` is every request, as "METHOD /path".
 */
export function dashboardHandlers(
  boards: Board[],
  summaries: Record<string, LoopSummary[]> = {},
  discussions: DiscussionInboxRow[] = [],
  proposals: WaitingReferenceProposal[] = [],
  unreadable: string[] = [],
) {
  const state = { requests: [] as string[] };
  const handlers = [
    // Answers nothing, so MSW moves on to the next handler: this one only records the request.
    http.all(apiPath("/*"), ({ request }) => {
      state.requests.push(`${request.method} ${requestPath(request)}`);
    }),
    http.get(apiPath("/boards"), () =>
      ok(boards, { total: boards.length, limit: 50, offset: 0, has_more: false }),
    ),
    http.get(apiPath("/discussions/inbox"), () =>
      ok({ items: discussions, total: discussions.length }),
    ),
    http.get(apiPath("/reference-material/proposals"), () =>
      ok({ items: proposals, total: proposals.length }),
    ),
    http.get(apiPath("/loops/waiting"), () => ok(waitingAnswer(boards, summaries, unreadable))),
    http.get(apiPath("/boards/:boardId/loop-summaries"), ({ params }) => {
      const id = String(params.boardId);
      const loops = summaries[id] ?? [];
      return ok({ board_id: id, loops, count: loops.length });
    }),
  ];
  return { state, handlers };
}
