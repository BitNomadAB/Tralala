import { CornerDownLeft } from "lucide-react";
import { Chip } from "@/components/ui/chip";
import { cn } from "@/lib/utils";
import { optionId, type FindGroup, type FindRow } from "./findRules";

/**
 * The hits as a grouped listbox (WAI-ARIA combobox pattern): each group is labelled by its
 * heading, and a group the server cut short says so in that heading. Focus stays in the field; a
 * press on a row opens it without taking the focus away first.
 */
export function FindList({
  listId,
  groups,
  highlightedId,
  onChoose,
}: {
  listId: string;
  groups: readonly FindGroup[];
  highlightedId: string | null;
  onChoose: (row: FindRow) => void;
}) {
  return (
    <div id={listId} role="listbox" aria-label="Search results" className="py-1">
      {groups.map((group) => {
        const headingId = `${listId}-${group.id}-heading`;
        return (
          <div key={group.id} role="group" aria-labelledby={headingId}>
            <div
              role="presentation"
              id={headingId}
              className="px-3 pb-1 pt-2 text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]"
            >
              {group.heading}
              {group.cut ? (
                <>
                  {" "}
                  <span className="font-normal normal-case tracking-normal">({group.cut})</span>
                </>
              ) : null}
            </div>
            {group.rows.map((row) => (
              <FindOption
                key={row.id}
                id={optionId(listId, row)}
                row={row}
                highlighted={row.id === highlightedId}
                onChoose={onChoose}
              />
            ))}
          </div>
        );
      })}
    </div>
  );
}

function FindOption({
  id,
  row,
  highlighted,
  onChoose,
}: {
  id: string;
  row: FindRow;
  highlighted: boolean;
  onChoose: (row: FindRow) => void;
}) {
  return (
    <div
      id={id}
      role="option"
      aria-selected={highlighted}
      tabIndex={-1}
      onMouseDown={(event) => {
        event.preventDefault();
        onChoose(row);
      }}
      className={cn(
        "flex cursor-pointer items-start gap-2 border-l-2 px-3 py-1.5 text-sm",
        highlighted
          ? "border-[var(--primary)] bg-[var(--surface-raised)] text-[var(--foreground)]"
          : "border-transparent text-[var(--foreground)] hover:bg-[var(--surface-raised)]",
      )}
    >
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline gap-2">
          {row.key ? <span className="shrink-0 font-semibold">{row.key}</span> : null}
          {/* Spaces between the parts, so the option's accessible name reads as words. */}
          {row.key ? " " : null}
          <span className={cn("min-w-0 break-words", highlighted && "font-semibold")}>
            {row.title}
          </span>
          {row.mark ? " " : null}
          {row.mark ? <Chip className="shrink-0 py-0 text-xs">{row.mark}</Chip> : null}
        </span>
        {row.detail ? (
          <>
            {" "}
            <span
              title={row.detail}
              className="block truncate text-xs text-[var(--muted-foreground)]"
            >
              {row.detail}
            </span>
          </>
        ) : null}
        {row.facts.length > 0 ? (
          <>
            {" "}
            <span className="block text-xs text-[var(--muted-foreground)]">
              {row.facts.join(" · ")}
            </span>
          </>
        ) : null}
      </span>
      <CornerDownLeft
        size={12}
        aria-hidden="true"
        className={highlighted ? "mt-1 shrink-0" : "invisible mt-1 shrink-0"}
      />
    </div>
  );
}
