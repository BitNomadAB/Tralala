import { KeptAnswer } from "@/components/ui/kept-answer";
import type { Board } from "@/lib/types";
import type { TileLoops } from "./boardSummaries";
import { BoardTile, type BoardLifecycleAction } from "./BoardTile";

/**
 * A named grid of board tiles. The dashboard shows two: the boards in use ("Boards") and, under a
 * heading of their own, the archived ones ("Archived boards"). `busy` while the tiles are the
 * answer to the search before, kept on screen until the new one comes: dimmed and inert, as
 * `KeptAnswer` keeps the history's rows, so no tile of the old answer is opened as if it were new.
 */
export function BoardGrid({
  label,
  busy = false,
  boards,
  loops,
  onLifecycle,
  onDelete,
}: {
  /** The list's accessible name. */
  label: string;
  busy?: boolean | undefined;
  boards: readonly Board[];
  /** What each board's tile says of its Loops, by board id. */
  loops: ReadonlyMap<string, TileLoops>;
  onLifecycle: (type: BoardLifecycleAction, board: Board) => void;
  onDelete: (board: Board) => void;
}) {
  return (
    <KeptAnswer stale={busy}>
      <ul
        aria-label={label}
        aria-busy={busy || undefined}
        className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3"
      >
        {boards.map((board) => (
          <BoardTile
            key={board.id}
            board={board}
            loops={loops.get(board.id)}
            onLifecycle={(type) => onLifecycle(type, board)}
            onDelete={() => onDelete(board)}
          />
        ))}
      </ul>
    </KeptAnswer>
  );
}
