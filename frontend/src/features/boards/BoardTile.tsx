import { Archive, ArchiveRestore, Copy, Download, Trash2 } from "lucide-react";
import { Link } from "react-router-dom";
import { Chip } from "@/components/ui/chip";
import { Menu, type MenuItem } from "@/components/ui/menu";
import { QuietPlaceholder, SkeletonLine } from "@/components/ui/placeholder";
import { api } from "@/lib/api";
import type { Board, BoardStatus } from "@/lib/types";
import { formatDate } from "@/lib/utils";
import { tileCounts, type BoardSummaries } from "./boardSummaries";

export type BoardLifecycleAction = "archive" | "restore" | "duplicate";

/** The chip a board shows when it is not simply in use; an active board shows none. */
const STATUS_CHIPS: Record<Exclude<BoardStatus, "active">, string> = {
  archived: "Archived",
  maintenance: "In maintenance",
  error: "Needs attention",
  migration_failed: "Migration failed",
};

/**
 * Whether the board's Loops are still on their way: asked (a board in maintenance is not) and
 * neither answered nor failed.
 */
function reading(summaries: BoardSummaries | undefined): boolean {
  return summaries !== undefined && !summaries.failed && summaries.loops === undefined;
}

/** "2 Loops in progress · 1 waits for you"; empty while there is nothing to say yet. */
function loopWords(board: Board, summaries: BoardSummaries | undefined): string {
  if (summaries === undefined) return "";
  if (summaries.failed) return "Loops could not be read";
  if (summaries.loops === undefined) return "";
  const { open, waiting } = tileCounts(summaries.loops, board.status !== "active");
  const progress = open === 1 ? "1 Loop in progress" : `${open} Loops in progress`;
  if (open === 0) return "No Loops in progress";
  return waiting === 0
    ? progress
    : `${progress} · ${waiting === 1 ? "1 waits" : `${waiting} wait`} for you`;
}

/**
 * One board on the dashboard, a place to go: its name (a link, so it opens in a new tab too), one
 * line of description, its Loops in small words and the last change. Until its Loops have answered
 * a quiet line stands where their words go, so the tile keeps its height; the dashboard's own
 * placeholder has already said what loads. The lifecycle actions sit in the quiet "more" menu.
 */
export function BoardTile({
  board,
  summaries,
  onLifecycle,
  onDelete,
}: {
  board: Board;
  summaries: BoardSummaries | undefined;
  onLifecycle: (type: BoardLifecycleAction) => void;
  onDelete: () => void;
}) {
  const archived = board.status === "archived";
  const items: MenuItem[] = [
    {
      label: "Duplicate board",
      icon: <Copy size={14} />,
      onSelect: () => onLifecycle("duplicate"),
    },
    {
      label: "Export board",
      icon: <Download size={14} />,
      onSelect: () => window.location.assign(api.exportUrl(board.id)),
    },
    archived
      ? {
          label: "Restore board",
          icon: <ArchiveRestore size={14} />,
          onSelect: () => onLifecycle("restore"),
        }
      : {
          label: "Archive board",
          icon: <Archive size={14} />,
          onSelect: () => onLifecycle("archive"),
        },
    {
      label: "Delete board",
      icon: <Trash2 size={14} />,
      danger: true,
      disabled: !archived,
      hint: archived ? undefined : "Archive the board first",
      onSelect: onDelete,
    },
  ];
  const words = loopWords(board, summaries);

  return (
    <li className="card-surface flex flex-col gap-2 p-4" data-board-id={board.id}>
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Link
              to={`/boards/${board.id}`}
              className="min-w-0 break-words text-left text-[15px] font-semibold text-[var(--foreground)] hover:text-[var(--primary)] hover:underline"
            >
              {board.name}
            </Link>
            {board.status === "active" ? null : <Chip>{STATUS_CHIPS[board.status]}</Chip>}
          </div>
          {/* Three lines at most; the board page the name links to shows all of it. */}
          <p className="mt-1 line-clamp-3 break-words text-sm text-[var(--muted-foreground)]">
            {board.description || "No description"}
          </p>
        </div>
        <Menu label={`More actions for ${board.name}`} items={items} />
      </div>
      <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 text-xs tabular-nums text-[var(--foreground-faint)]">
        {reading(summaries) ? (
          <QuietPlaceholder>
            <SkeletonLine className="w-40" />
          </QuietPlaceholder>
        ) : words ? (
          <span>{words}</span>
        ) : null}
        <span>Updated {formatDate(board.updated_at)}</span>
      </div>
    </li>
  );
}
