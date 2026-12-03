import type { LogFilters, LogOrder, LogOutcome, LogQuery, LogSort } from "@/lib/types";

/** Every page of the log is cached under this key, so a change to the log refreshes them all. */
export const LOG_KEY = ["log"] as const;

/** How many rows one page of the log lists. */
export const LOG_PAGE_SIZE = 50;

const SORTS: readonly LogSort[] = ["ts", "status", "duration_ms", "outcome"];
const ORDERS: readonly LogOrder[] = ["asc", "desc"];
const OUTCOMES: readonly LogOutcome[] = ["error", "refused", "ok"];

/**
 * The filters as the address spells them, "" for one not set: the free text as typed, the days
 * from and to (YYYY-MM-DD, in the reader's own time zone), the outcome and an HTTP code.
 */
export interface LogPageFilters {
  q: string;
  from: string;
  to: string;
  outcome: LogOutcome | "";
  status: string;
}

/**
 * What the log page shows, read from and written to the address's query string, so a link opens
 * the same rows: the filters, the order and the page (counted from 1).
 */
export interface LogSelection {
  filters: LogPageFilters;
  sort: LogSort;
  order: LogOrder;
  page: number;
}

export const NO_FILTERS: LogPageFilters = { q: "", from: "", to: "", outcome: "", status: "" };

/** Everything, newest first, the first page: what the page shows with nothing in its address. */
export const DEFAULT_SELECTION: LogSelection = {
  filters: NO_FILTERS,
  sort: "ts",
  order: "desc",
  page: 1,
};

/** The query-string names of the filters, in the order the address lists them. */
const FILTER_NAMES = ["q", "from", "to", "outcome", "status"] as const;

function oneOf<T extends string>(choices: readonly T[], value: string | null): T | undefined {
  return choices.find((choice) => choice === value);
}

/** A page number from the address: a whole number from 1; anything else is the first page. */
function parsePage(value: string | null): number {
  if (value === null || !/^\d+$/.test(value)) return 1;
  return Math.max(1, Number(value));
}

/** Whether `value` is a calendar day written YYYY-MM-DD. */
export function isDay(value: string): boolean {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return false;
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return (
    date.getFullYear() === Number(match[1]) &&
    date.getMonth() === Number(match[2]) - 1 &&
    date.getDate() === Number(match[3])
  );
}

/** Whether `value` is an HTTP status code, 100 to 599. */
export function isStatusCode(value: string): boolean {
  return /^[1-5]\d\d$/.test(value);
}

/** The first moment of `day` in the reader's time zone, as ISO 8601 UTC. */
export function dayStart(day: string): string {
  const [year = 0, month = 1, date = 1] = day.split("-").map(Number);
  return new Date(year, month - 1, date).toISOString();
}

/** The last moment of `day` in the reader's time zone, as ISO 8601 UTC, so `to` takes it all in. */
export function dayEnd(day: string): string {
  const [year = 0, month = 1, date = 1] = day.split("-").map(Number);
  return new Date(new Date(year, month - 1, date + 1).getTime() - 1).toISOString();
}

/** The filters the query string names; one it spells wrong is not set. */
function parseFilters(params: URLSearchParams): LogPageFilters {
  const day = (name: string) => {
    const value = params.get(name) ?? "";
    return isDay(value) ? value : "";
  };
  const status = params.get("status") ?? "";
  return {
    q: params.get("q") ?? "",
    from: day("from"),
    to: day("to"),
    outcome: oneOf(OUTCOMES, params.get("outcome")) ?? "",
    status: isStatusCode(status) ? status : "",
  };
}

/** The selection the query string names; what it leaves out or spells wrong is the default. */
export function parseSelection(params: URLSearchParams): LogSelection {
  return {
    filters: parseFilters(params),
    sort: oneOf(SORTS, params.get("sort")) ?? DEFAULT_SELECTION.sort,
    order: oneOf(ORDERS, params.get("order")) ?? DEFAULT_SELECTION.order,
    page: parsePage(params.get("page")),
  };
}

/** The query string of `selection`, naming only what is set and differs from the default. */
export function selectionParams(selection: LogSelection): URLSearchParams {
  const params = new URLSearchParams();
  for (const name of FILTER_NAMES) {
    const value = selection.filters[name];
    if (value !== "") params.set(name, value);
  }
  if (selection.sort !== DEFAULT_SELECTION.sort) params.set("sort", selection.sort);
  if (selection.order !== DEFAULT_SELECTION.order) params.set("order", selection.order);
  if (selection.page > 1) params.set("page", String(selection.page));
  return params;
}

/** Whether any filter is set. */
export function isFiltered(filters: LogPageFilters): boolean {
  return FILTER_NAMES.some((name) => filters[name] !== "");
}

/** The filters as the server takes them: the days as moments, the text without its edges. */
export function serverFilters(filters: LogPageFilters): LogFilters {
  const q = filters.q.trim();
  return {
    from: filters.from ? dayStart(filters.from) : undefined,
    to: filters.to ? dayEnd(filters.to) : undefined,
    outcome: filters.outcome || undefined,
    status: filters.status ? Number(filters.status) : undefined,
    q: q || undefined,
  };
}

/** The request for the page `selection` shows. */
export function selectionQuery(selection: LogSelection): LogQuery {
  return {
    ...serverFilters(selection.filters),
    sort: selection.sort,
    order: selection.order,
    limit: LOG_PAGE_SIZE,
    offset: (selection.page - 1) * LOG_PAGE_SIZE,
  };
}

/** The selection with `change` made to its filters: a new selection starts at page 1. */
export function filteredBy(selection: LogSelection, change: Partial<LogPageFilters>): LogSelection {
  return { ...selection, filters: { ...selection.filters, ...change }, page: 1 };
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
