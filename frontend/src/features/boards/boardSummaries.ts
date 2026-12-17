import { personActionWords, type LoopNextAction } from "@/features/loops/loopNextAction";
import { pocWords } from "@/features/loops/pocDecisions";
import type { Board, LoopSummary, WaitingLoops, WorkflowMode } from "@/lib/types";

/** The board a row of "Waits for you" names: as the server's answer gives it. */
export interface WaitingBoard {
  id: string;
  name: string;
  workflow_mode: WorkflowMode;
}

/**
 * One row of "Waits for you": a Loop whose next step is a person's decision (`next`), or whose POC
 * decisions wait for a review or that misses something from a person (`poc`, to its Decisions tab).
 */
export interface WaitingRow {
  board: WaitingBoard;
  loop: LoopSummary;
  action: LoopNextAction;
  kind: "next" | "poc";
}

/**
 * What a board's tile says of its Loops: still on their way, not readable, or its open Loops and
 * how many of them wait for the person.
 */
export type TileLoops =
  { state: "pending" } | { state: "failed" } | { state: "read"; open: number; waiting: number };

/**
 * The boards as the dashboard groups them: the ones in use, and the archived ones, which are
 * read-only and sit under a heading of their own. Each group keeps the order it was given.
 */
export function groupBoards(boards: readonly Board[]): { inUse: Board[]; readOnly: Board[] } {
  return {
    inUse: boards.filter((board) => board.status !== "archived"),
    readOnly: boards.filter((board) => board.status === "archived"),
  };
}

/**
 * The rows of "Waits for you" from the server's answer (`GET /loops/waiting`), in its order: the
 * server decides which Loops wait for a person and names the action, and the words are the UI's.
 */
export function waitingRows(answer: WaitingLoops | undefined): WaitingRow[] {
  return (answer?.items ?? []).map((item) => {
    const board = { id: item.board_id, name: item.board_name, workflow_mode: item.workflow_mode };
    if (item.action === "review_decisions") {
      const quietDecisions = item.workflow_mode === "fasttrack";
      return {
        board,
        loop: item.loop,
        action: pocWords(item.loop, { quietDecisions }),
        kind: "poc",
      };
    }
    return {
      board,
      loop: item.loop,
      action: personActionWords(item.action, item.loop),
      kind: "next",
    };
  });
}

/**
 * What each board's tile says of its Loops, by board id, from the same answer: only a board in use
 * is counted (an archived one is read-only, and nothing waits there), and while the answer has not
 * come each of them is still on its way. A board the server could not read, or every board when
 * the request failed, says so.
 */
export function tileLoops(
  boards: readonly Board[],
  answer: WaitingLoops | undefined,
  failed: boolean,
): Map<string, TileLoops> {
  const counted = new Map((answer?.boards ?? []).map((entry) => [entry.board_id, entry]));
  const unreadable = new Set(answer?.unreadable ?? []);
  const tiles = new Map<string, TileLoops>();
  for (const board of boards) {
    if (board.status !== "active") continue;
    const entry = counted.get(board.id);
    if (failed || unreadable.has(board.id)) tiles.set(board.id, { state: "failed" });
    else if (answer === undefined) tiles.set(board.id, { state: "pending" });
    else if (entry)
      tiles.set(board.id, { state: "read", open: entry.open, waiting: entry.waiting });
  }
  return tiles;
}
