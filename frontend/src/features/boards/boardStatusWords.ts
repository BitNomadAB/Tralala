import type { BoardStatus } from "@/lib/types";

/**
 * The words a board's status is shown with when the board is not simply in use: the chip on its
 * tile and the mark on its row in the header search. An active board shows none.
 */
export const BOARD_STATUS_WORDS: Record<Exclude<BoardStatus, "active">, string> = {
  archived: "Archived",
  maintenance: "In maintenance",
  error: "Needs attention",
  migration_failed: "Migration failed",
};
