import type { BadgeTone } from "@/components/ui/badge";
import type { LogOutcome, LogRow } from "@/lib/types";

/** What a cell shows for a field the line does not have. */
export const NONE = "—";

/** The outcome as a person reads it, and the colour of its badge. */
export const OUTCOMES: Record<LogOutcome, { label: string; tone: BadgeTone }> = {
  error: { label: "Error", tone: "danger" },
  refused: { label: "Refused", tone: "warning" },
  ok: { label: "OK", tone: "success" },
};

/** A line's time in the reader's own time zone and locale, to the second. */
export function formatTime(ts: string): string {
  const date = new Date(ts);
  if (Number.isNaN(date.getTime())) return ts;
  return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "medium" });
}

/** How long a request took: "85 ms" below a second, "1.2 s" from one. */
export function formatDuration(ms: number | null): string {
  if (ms === null) return NONE;
  if (ms < 1000) return `${String(Math.round(ms))} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

/** Where a request went, or what happened when the line is not a request. */
export function placeOf(row: LogRow): string {
  return row.path ?? row.event;
}
