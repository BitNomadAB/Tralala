import { http } from "msw";
import type { Discussion } from "@/lib/types";
import { boardThread } from "./boardDiscussions";
import { board } from "./boards";
import { apiPath, failure, ok } from "./envelope";

export const GLOBAL_ID = "global-board";
export const GLOBAL_BOARD = board(GLOBAL_ID, "Global threads", {
  description: "Threads that belong to no project.",
  is_global: true,
});

/** A thread on the global board: the board fixture's own thread with `extra` over it. */
export function globalThread(id: string, title: string, extra: Partial<Discussion> = {}) {
  return boardThread({ id, title, goal: `${title}?`, participant_count: 0, ...extra });
}

/** What the global board's list and create were asked: each list's query, each create's body. */
export interface GlobalThreadsState {
  threads: Discussion[];
  queries: URLSearchParams[];
  created: unknown[];
}

/**
 * `GET /boards/global` answering the global board, `GET /boards/{global}/discussions` the threads
 * that match `scope` and `state` (open is every status but closed), and `POST` the same path
 * adding an open thread with the body's title and question, which later lists show.
 */
export function globalThreadHandlers(threads: Discussion[]) {
  const state: GlobalThreadsState = { threads: [...threads], queries: [], created: [] };
  const path = apiPath(`/boards/${GLOBAL_ID}/discussions`);
  const handlers = [
    http.get(apiPath("/boards/global"), () => ok(GLOBAL_BOARD)),
    http.get(path, ({ request }) => {
      const query = new URL(request.url).searchParams;
      state.queries.push(query);
      const wanted = query.get("state");
      const items = state.threads.filter(
        (thread) =>
          query.get("scope") === "board" &&
          (wanted === null || (wanted === "closed") === (thread.status === "closed")),
      );
      // The server sends at most `limit` (50 unless asked) and counts them all.
      const limit = Number(query.get("limit") ?? 50);
      return ok({ items: items.slice(0, limit), total: items.length });
    }),
    http.post(path, async ({ request }) => {
      const body: unknown = await request.json();
      state.created.push(body);
      const field = (name: string): string => {
        const value: unknown = typeof body === "object" && body ? Reflect.get(body, name) : null;
        return typeof value === "string" ? value : "";
      };
      const created = globalThread(`asked-${String(state.created.length)}`, field("title"), {
        goal: field("goal"),
        status: "open",
      });
      state.threads.unshift(created);
      return ok(created);
    }),
  ];
  return { state, handlers };
}

/** `GET /boards/global` before the server has made the board. */
export const globalBoardMissing = http.get(apiPath("/boards/global"), () =>
  failure(404, "global_board_missing", "The global board does not exist yet"),
);
