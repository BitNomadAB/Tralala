import { HeldButton } from "@/components/ui/held-button";
import { useAnnounceResults } from "@/features/boards/resultAnnouncements";
import { rangeText } from "@/features/boards/waitsPaging";
import { lastPage } from "./logSelection";

/**
 * Which rows the page shows ("Rows 51–100 of 230"), with Previous and Next under the table. The
 * server says how many rows the selection holds; the page is counted from 1. A button that leads
 * nowhere stays where it is, unavailable (`aria-disabled`), so it keeps the focus, and a page that
 * has arrived is announced, since the rows change under the buttons without moving the focus.
 */
export function LogPager({
  page,
  offset,
  shown,
  total,
  settled,
  onPage,
}: {
  page: number;
  /** The index of the page's first row in the selection. */
  offset: number;
  /** How many rows the page holds. */
  shown: number;
  /** How many rows the selection holds. */
  total: number;
  /** Whether the rows on screen are the page asked for, not the one before it. */
  settled: boolean;
  onPage: (page: number) => void;
}) {
  const pages = lastPage(total);
  const range = `Rows ${rangeText({ page: page - 1, pages, start: offset, end: offset + shown }, total)}`;
  useAnnounceResults(String(page), settled, `${range}.`);
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p className="m-0 text-xs tabular-nums text-[var(--foreground-faint)]">{range}</p>
      {pages > 1 ? (
        <div className="flex gap-1.5">
          <HeldButton
            size="sm"
            variant="secondary"
            held={page <= 1}
            onClick={() => onPage(page - 1)}
          >
            Previous
          </HeldButton>
          <HeldButton
            size="sm"
            variant="secondary"
            held={page >= pages}
            onClick={() => onPage(page + 1)}
          >
            Next
          </HeldButton>
        </div>
      ) : null}
    </div>
  );
}
