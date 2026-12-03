import { ArrowDown, ArrowUp, ArrowUpDown, ChevronRight } from "lucide-react";
import { useId, useState } from "react";
import { Badge } from "@/components/ui/badge";
import type { LogRow, LogSort } from "@/lib/types";
import { cn } from "@/lib/utils";
import { formatDuration, formatTime, NONE, OUTCOMES, placeOf } from "./logFormat";
import { LogRowDetail } from "./LogRowDetail";
import { ariaSort, type LogSelection } from "./logSelection";

/** The table's columns in order; a column with `sort` orders the log by that field. */
const COLUMNS: readonly { label: string; sort?: LogSort }[] = [
  { label: "Time", sort: "ts" },
  { label: "Outcome", sort: "outcome" },
  { label: "HTTP code", sort: "status" },
  { label: "Method" },
  { label: "Address or event" },
  { label: "Time taken", sort: "duration_ms" },
  { label: "Request id" },
];

const CELL = "px-3 py-2 align-top";

/**
 * One page of the log as a table. The headers of the columns the server sorts by are buttons that
 * say the order with `aria-sort`; the time of each row is a button that shows every field of the
 * line under it. `busy` marks the rows as being replaced while the next page is on its way, and
 * they stay readable meanwhile.
 */
export function LogTable({
  rows,
  selection,
  busy,
  onSort,
}: {
  rows: readonly LogRow[];
  selection: LogSelection;
  busy: boolean;
  onSort: (column: LogSort) => void;
}) {
  return (
    <div className="card-surface scrollbar-thin overflow-x-auto">
      <table
        aria-busy={busy}
        className={cn("w-full border-collapse text-left text-xs", busy && "opacity-70")}
      >
        <caption className="sr-only">The installation's log</caption>
        <thead>
          <tr className="border-b border-[var(--border)] text-[var(--muted-foreground)]">
            {COLUMNS.map(({ label, sort }) =>
              sort ? (
                <th
                  key={label}
                  scope="col"
                  aria-sort={ariaSort(selection, sort)}
                  className="px-1 py-1 font-medium"
                >
                  <SortButton
                    label={label}
                    state={ariaSort(selection, sort)}
                    onClick={() => onSort(sort)}
                  />
                </th>
              ) : (
                <th key={label} scope="col" className={cn(CELL, "font-medium")}>
                  {label}
                </th>
              ),
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <LogTableRow key={row.id} row={row} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SortButton({
  label,
  state,
  onClick,
}: {
  label: string;
  state: "ascending" | "descending" | "none";
  onClick: () => void;
}) {
  const Icon = state === "ascending" ? ArrowUp : state === "descending" ? ArrowDown : ArrowUpDown;
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex items-center gap-1 rounded-md px-2 py-1 hover:bg-[var(--surface-raised)] hover:text-[var(--foreground)] focus-visible:outline-2 focus-visible:outline-[var(--ring)]"
    >
      {label}
      <Icon size={12} aria-hidden="true" className={cn(state === "none" && "opacity-50")} />
    </button>
  );
}

/** One line of the log, and every field of it under the line while it is open. */
function LogTableRow({ row }: { row: LogRow }) {
  const [open, setOpen] = useState(false);
  const detailId = useId();
  const outcome = OUTCOMES[row.outcome];
  return (
    <>
      <tr className="border-b border-[var(--border-soft)]">
        <td className={CELL}>
          <button
            type="button"
            aria-expanded={open}
            aria-controls={open ? detailId : undefined}
            onClick={() => setOpen((current) => !current)}
            className="inline-flex items-start gap-1 whitespace-nowrap rounded-sm text-left hover:text-[var(--primary)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)]"
          >
            <ChevronRight
              size={13}
              aria-hidden="true"
              className={cn(
                "mt-px shrink-0 transition-transform duration-150 motion-reduce:transition-none",
                open && "rotate-90",
              )}
            />
            {formatTime(row.ts)}
          </button>
        </td>
        <td className={CELL}>
          <Badge tone={outcome.tone}>{outcome.label}</Badge>
        </td>
        <td className={cn(CELL, "tabular-nums")}>{row.status ?? NONE}</td>
        <td className={CELL}>{row.method ?? NONE}</td>
        <td className={cn(CELL, "font-mono [overflow-wrap:anywhere]")}>{placeOf(row)}</td>
        <td className={cn(CELL, "whitespace-nowrap tabular-nums")}>
          {formatDuration(row.duration_ms)}
        </td>
        <td className={cn(CELL, "font-mono text-[var(--muted-foreground)]")}>
          {row.request_id ?? NONE}
        </td>
      </tr>
      {open ? (
        <tr id={detailId} className="border-b border-[var(--border-soft)] bg-[var(--surface)]">
          <td colSpan={COLUMNS.length} className="px-4">
            <LogRowDetail row={row} />
          </td>
        </tr>
      ) : null}
    </>
  );
}
