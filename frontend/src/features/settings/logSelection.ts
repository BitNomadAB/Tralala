import type { LogOrder, LogQuery, LogSort } from "@/lib/types";

/** Every page of the log is cached under this key, so a change to the log refreshes them all. */
export const LOG_KEY = ["log"] as const;

/** How many rows one page of the log lists. */
export const LOG_PAGE_SIZE = 50;

const SORTS: readonly LogSort[] = ["ts", "status", "duration_ms", "outcome"];
const ORDERS: readonly LogOrder[] = ["asc", "desc"];

/**
 * What the log page shows, read from and written to the address's query string, so a link opens
 * the same rows: the order and the page (counted from 1).
 */
export interface LogSelection {
  sort: LogSort;
  order: LogOrder;
  page: number;
}

/** Newest first, the first page: what the page shows with nothing in its address. */
export const DEFAULT_SELECTION: LogSelection = { sort: "ts", order: "desc", page: 1 };

function oneOf<T extends string>(choices: readonly T[], value: string | null): T | undefined {
  return choices.find((choice) => choice === value);
}

/** A page number from the address: a whole number from 1; anything else is the first page. */
function parsePage(value: string | null): number {
  if (value === null || !/^\d+$/.test(value)) return 1;
  return Math.max(1, Number(value));
}

/** The selection the query string names; what it leaves out or spells wrong is the default. */
export function parseSelection(params: URLSearchParams): LogSelection {
  return {
    sort: oneOf(SORTS, params.get("sort")) ?? DEFAULT_SELECTION.sort,
    order: oneOf(ORDERS, params.get("order")) ?? DEFAULT_SELECTION.order,
    page: parsePage(params.get("page")),
  };
}

/** The query string of `selection`, naming only what differs from the default. */
export function selectionParams(selection: LogSelection): URLSearchParams {
  const params = new URLSearchParams();
  if (selection.sort !== DEFAULT_SELECTION.sort) params.set("sort", selection.sort);
  if (selection.order !== DEFAULT_SELECTION.order) params.set("order", selection.order);
  if (selection.page > 1) params.set("page", String(selection.page));
  return params;
}

/** The request for the page `selection` shows. */
export function selectionQuery(selection: LogSelection): LogQuery {
  return {
    sort: selection.sort,
    order: selection.order,
    limit: LOG_PAGE_SIZE,
    offset: (selection.page - 1) * LOG_PAGE_SIZE,
  };
}

/**
 * The selection after a click on the header of `column`: the column shown flips its order, another
 * one starts with the largest (or newest) first. Either way the list starts again at page 1.
 */
export function sortedBy(selection: LogSelection, column: LogSort): LogSelection {
  const order: LogOrder =
    selection.sort === column ? (selection.order === "desc" ? "asc" : "desc") : "desc";
  return { ...selection, sort: column, order, page: 1 };
}

/** What `aria-sort` says on the header of `column`. */
export function ariaSort(
  selection: LogSelection,
  column: LogSort,
): "ascending" | "descending" | "none" {
  if (selection.sort !== column) return "none";
  return selection.order === "asc" ? "ascending" : "descending";
}

/** How many pages `total` rows fill; an empty log still has its one (empty) page. */
export function lastPage(total: number): number {
  return Math.max(1, Math.ceil(total / LOG_PAGE_SIZE));
}
