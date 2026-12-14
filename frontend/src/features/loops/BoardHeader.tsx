import {
  Archive,
  ArchiveRestore,
  BookOpen,
  History,
  LayoutTemplate,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { Chip } from "@/components/ui/chip";
import { Menu, type MenuItem } from "@/components/ui/menu";
import { ReasonButton } from "@/components/ui/reason-button";
import type { BoardLifecycleAction } from "@/features/boards/BoardTile";
import { FasttrackChip } from "@/features/boards/FasttrackChip";
import type { Board } from "@/lib/types";

/** Why New Loop is held on a board that is not in use (archived, in maintenance). */
export const READ_ONLY_BOARD = "The board is read-only";

/**
 * The board page's head: the board's name as the page title, its description under it, a "Read
 * only" chip on an archived board, the quiet menu (edit, reference material, templates, history,
 * archive or restore, delete) and New Loop, the one primary button. `showNewLoop` is false while the empty list
 * carries New Loop itself, so the page has one. The global board (`is_global`) is not a project:
 * the server refuses to rename, archive or delete it or to give it a Loop, so its menu offers only
 * its reference material and its history, and there is no New Loop. On a board that is not in use New Loop stays, held, and
 * says why. The page draws the head once the board and its Loops have answered, so New Loop does
 * not appear here and then move into the empty list.
 */
export function BoardHeader({
  board,
  showNewLoop,
  onNewLoop,
  onEdit,
  onLifecycle,
  onDelete,
}: {
  board: Board;
  showNewLoop: boolean;
  onNewLoop: () => void;
  onEdit: () => void;
  onLifecycle: (type: BoardLifecycleAction) => void;
  onDelete: () => void;
}) {
  const navigate = useNavigate();
  const archived = board.status === "archived";
  const history: MenuItem = {
    label: "Board history",
    icon: <History size={14} />,
    onSelect: () => {
      void navigate(`/boards/${board.id}/history`);
    },
  };
  const reference: MenuItem = {
    label: "Reference material",
    icon: <BookOpen size={14} />,
    onSelect: () => {
      void navigate(`/boards/${board.id}/reference`);
    },
  };
  const items: MenuItem[] = board.is_global
    ? [reference, history]
    : [
        { label: "Edit board", icon: <Pencil size={14} />, onSelect: onEdit },
        reference,
        {
          label: "Board templates",
          icon: <LayoutTemplate size={14} />,
          onSelect: () => {
            void navigate("/settings");
          },
        },
        history,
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

  return (
    <header className="flex flex-wrap items-start gap-3">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2.5">
          {/* A long name wraps instead of being cut off (WCAG 1.4.10). */}
          <h1 className="min-w-0 break-words text-2xl font-semibold tracking-tight">
            {board.name}
          </h1>
          {board.workflow_mode === "fasttrack" ? <FasttrackChip /> : null}
          {archived ? <Chip>Archived</Chip> : null}
        </div>
        {board.description ? (
          <p className="m-0 mt-2 max-w-[62ch] text-[15.5px] leading-relaxed text-[var(--muted-foreground)]">
            {board.description}
          </p>
        ) : null}
      </div>
      <div className="flex items-center gap-1.5">
        <Menu label="Board actions" items={items} />
        {showNewLoop && !board.is_global ? (
          <ReasonButton
            onClick={onNewLoop}
            disabledReason={board.status === "active" ? undefined : READ_ONLY_BOARD}
          >
            <Plus size={15} /> New Loop
          </ReasonButton>
        ) : null}
      </div>
    </header>
  );
}
