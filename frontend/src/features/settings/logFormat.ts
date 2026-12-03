import type { BadgeTone } from "@/components/ui/badge";
import type { LogFacts, LogOutcome, LogRow } from "@/lib/types";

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

/** A count with its thousands grouped, as the page's English text writes it: "12,345". */
export function formatCount(count: number): string {
  return count.toLocaleString("en-US");
}

/** A day in the reader's own locale: how far back the log reaches. */
export function formatDay(ts: string): string {
  const date = new Date(ts);
  if (Number.isNaN(date.getTime())) return ts;
  return date.toLocaleDateString(undefined, { dateStyle: "medium" });
}

/**
 * What the log holds as a whole, in a line: how many rows, how far back, its ceiling, and the
 * build that wrote it ("unknown" when the build carries no stamp). A ceiling of 0 means there is
 * none, so the sentence leaves it out.
 */
export function factsText(facts: LogFacts): string {
  const keeps = facts.max_rows > 0 ? ` and keeps at most ${formatCount(facts.max_rows)}` : "";
  const holds =
    facts.row_count === 0 || facts.oldest_ts === null
      ? `The log holds no rows yet${keeps}.`
      : `The log holds ${formatCount(facts.row_count)} ${facts.row_count === 1 ? "row" : "rows"}, back to ${formatDay(facts.oldest_ts)}${keeps ? `,${keeps}` : ""}.`;
  const build =
    facts.build === "unknown" ? "This build carries no stamp." : `Build ${facts.build}.`;
  return `${holds} ${build}`;
}
