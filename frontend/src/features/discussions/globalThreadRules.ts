import { ApiError } from "@/lib/api";
import type { BoardDiscussionFilter } from "./boardDiscussionRules";

/**
 * The words of global threads: questions that belong to no project, asked from the Discussions
 * page with Ask globally. A global thread is a discussion on the installation's one global board,
 * so it lists, opens, closes and takes comments as a discussion on any board does.
 */

/** The section's heading on the Discussions page, and the global board's name. */
export const GLOBAL_THREADS = "Global threads";

/** The button that opens the form, and the form's title. */
export const ASK_GLOBALLY = "Ask globally";

/** The one sentence under the form's title. */
export const ASK_GLOBALLY_SENTENCE =
  "Ask a question that belongs to no project. It opens a thread under Global threads.";

/** What the section says before the server has made the global board. */
export const GLOBAL_NOT_AVAILABLE = "Global threads are not available yet.";

/** The code `GET /boards/global` answers before the server has made the board. */
export const GLOBAL_BOARD_MISSING = "global_board_missing";

/** The global board does not exist yet: the page says so quietly and offers no button. */
export function isGlobalBoardMissing(error: unknown): boolean {
  return error instanceof ApiError && error.code === GLOBAL_BOARD_MISSING;
}

/** What the list says while it has nothing to show under the filter. */
export function noGlobalThread(filter: BoardDiscussionFilter): string {
  return filter === "closed"
    ? "No closed global thread."
    : "No open global thread. Start one with Ask globally.";
}

/** The accessible name of the list under the filter. */
export function globalThreadsLabel(filter: BoardDiscussionFilter): string {
  return filter === "closed" ? "Closed global threads" : "Open global threads";
}
