import { Search } from "lucide-react";
import type { Dispatch, SetStateAction } from "react";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { useAnnounceWhen } from "@/components/ui/useAnnounce";
import { onChoice } from "@/lib/choice";
import { describeError } from "@/lib/describeError";
import type { Priority } from "@/lib/types";
import { matchShownText, type TicketFilters } from "./useLoopCards";

/** The priorities the filter offers, and "" for any. */
const PRIORITY_FILTERS: readonly (Priority | "")[] = ["", "low", "medium", "high", "urgent"];

/**
 * The Kanban's filters: words, a priority, overdue only. The server searches. Once it has
 * answered, `matchCount` shows beside them and a screen reader hears it (WCAG 4.1.3), since the
 * columns change without the focus moving. While a new filter is answered `matchCount` is null,
 * so the count of the filter before is neither shown nor said; a search that failed says so.
 */
export function KanbanFilters({
  filters,
  onFiltersChange,
  matchCount,
  matchShown = null,
  searchError = null,
}: {
  filters: TicketFilters;
  onFiltersChange: Dispatch<SetStateAction<TicketFilters>>;
  /** Every Ticket the filters match, as the server counts them. */
  matchCount: number | null;
  /** How many of them the server sent, fewer than `matchCount` when the answer is cut. */
  matchShown?: number | null | undefined;
  searchError?: Error | null | undefined;
}) {
  const matches = matchCount === null ? "" : matchShownText(matchCount, matchShown ?? matchCount);
  useAnnounceWhen(matchCount !== null, matches);
  return (
    <div className="flex flex-wrap items-center justify-end gap-2">
      {searchError ? (
        <p role="alert" className="text-xs text-[var(--destructive)]">
          {describeError(searchError, "The filter could not be applied.")}
        </p>
      ) : matches ? (
        <p className="text-xs text-[var(--muted-foreground)]">{matches}</p>
      ) : null}
      <div className="relative">
        <Search
          size={14}
          aria-hidden="true"
          className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]"
        />
        <Input
          className="h-8 w-44 pl-8"
          placeholder="Filter tickets"
          aria-label="Filter tickets"
          value={filters.q}
          onChange={(event) =>
            onFiltersChange((current) => ({ ...current, q: event.target.value }))
          }
        />
      </div>
      <Select
        aria-label="Filter by priority"
        className="h-8 w-auto"
        value={filters.priority}
        onChange={onChoice(PRIORITY_FILTERS, (priority) =>
          onFiltersChange((current) => ({ ...current, priority })),
        )}
      >
        <option value="">Any priority</option>
        <option value="low">Low</option>
        <option value="medium">Medium</option>
        <option value="high">High</option>
        <option value="urgent">Urgent</option>
      </Select>
      <Button
        size="sm"
        variant={filters.overdue ? "primary" : "quiet"}
        onClick={() => onFiltersChange((current) => ({ ...current, overdue: !current.overdue }))}
        aria-pressed={filters.overdue}
      >
        Overdue
      </Button>
    </div>
  );
}
