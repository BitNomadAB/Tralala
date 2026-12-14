import { Undo2 } from "lucide-react";

/**
 * "Review column" under a column's name: the Loop's one column where a person sends finished work
 * back. The column's menu moves the mark to another column or clears it.
 */
export function ReviewColumnMark() {
  return (
    <p
      className="m-0 flex items-center gap-1 px-2.5 pt-1 text-xs text-[var(--muted-foreground)]"
      title="Work in this column can be sent back"
    >
      <Undo2 size={12} aria-hidden="true" />
      Review column
    </p>
  );
}
