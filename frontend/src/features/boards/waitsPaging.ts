/** How many rows of "Waits for you" one page lists. */
export const WAITS_PAGE_SIZE = 10;

/** One page of a list: its number (from 0), how many pages there are and the rows it holds. */
export interface PageWindow {
  page: number;
  pages: number;
  /** The index of the page's first row. */
  start: number;
  /** The index after the page's last row. */
  end: number;
}

/** How many pages `total` rows fill; an empty list still has its one (empty) page. */
export function pageCount(total: number, size: number = WAITS_PAGE_SIZE): number {
  return Math.max(1, Math.ceil(total / size));
}

/**
 * The page `page` asks for among `total` rows: a page past the last one (the list shrank under it)
 * is the last one, and one before the first is the first.
 */
export function pageWindow(
  page: number,
  total: number,
  size: number = WAITS_PAGE_SIZE,
): PageWindow {
  const pages = pageCount(total, size);
  const shown = Math.min(Math.max(0, Math.floor(page)), pages - 1);
  const start = shown * size;
  return { page: shown, pages, start, end: Math.min(start + size, total) };
}

/** The rows of `items` that the page `window` lists. */
export function pageItems<T>(items: readonly T[], window: PageWindow): T[] {
  return items.slice(window.start, window.end);
}

/** Which rows the page lists and how many there are: "1–10 of 20", "21 of 21". */
export function rangeText(window: PageWindow, total: number): string {
  const first = window.start + 1;
  const rows = first === window.end ? `${first}` : `${first}–${window.end}`;
  return `${rows} of ${total}`;
}
