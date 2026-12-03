import type {
  ClientErrorReport,
  LogExportForm,
  LogFilters,
  LogPageData,
  LogQuery,
  LogSettings,
  PageMeta,
} from "../types";
import { API_BASE, json, request, type QueryValue } from "./client";

/** The query string of `pairs`, leaving out what is not set. */
function search(pairs: readonly (readonly [string, QueryValue])[]): string {
  const query = new URLSearchParams(
    pairs
      .filter(([, value]) => value !== undefined && value !== "")
      .map(([key, value]) => [key, String(value)]),
  );
  return query.toString();
}

/** The filters as the server names them, in a fixed order, so a page and its export agree. */
function filterPairs(filters: LogFilters): (readonly [string, QueryValue])[] {
  return [
    ["from", filters.from],
    ["to", filters.to],
    ["outcome", filters.outcome],
    ["status", filters.status],
    ["q", filters.q],
  ];
}

/** `path` with the query string of `pairs`, or without one when nothing is set. */
function withSearch(path: string, pairs: readonly (readonly [string, QueryValue])[]): string {
  const query = search(pairs);
  return query ? `${path}?${query}` : path;
}

/** The installation's own log, for an administrator: its pages, its export and how long it keeps. */
export const logApi = {
  /** One page of the log, newest first unless `sort` and `order` say otherwise. */
  async listLog(params: LogQuery): Promise<LogPageData & { meta?: PageMeta | undefined }> {
    const path = withSearch("/log", [
      ...filterPairs(params),
      ["sort", params.sort],
      ["order", params.order],
      ["limit", params.limit],
      ["offset", params.offset],
    ]);
    const result = await request<LogPageData>(path);
    return { rows: result.data.rows, log: result.data.log, meta: result.meta };
  },

  /**
   * The address of the export of the rows `filters` select, a JSON file the server sends as an
   * attachment: for a link, so the browser downloads it with the session, as a board export is.
   */
  logExportUrl(filters: LogFilters, form: LogExportForm): string {
    return `${API_BASE}${withSearch("/log/export", [...filterPairs(filters), ["form", form]])}`;
  },

  async getLogSettings(): Promise<LogSettings> {
    return json(await request<LogSettings>("/log/settings"));
  },

  /** A number of days outside the limits is refused with 422. */
  async saveLogSettings(keepDays: number): Promise<LogSettings> {
    return json(
      await request<LogSettings>("/log/settings", { method: "PUT", body: { keep_days: keepDays } }),
    );
  },

  /**
   * Tells the installation's own server about an error a page caught; the one log route a member
   * calls too. A session only (403 for a key), a few a minute (429 past them); answers 204.
   */
  async reportClientError(report: ClientErrorReport): Promise<void> {
    await request<undefined>("/log/client-errors", { method: "POST", body: report });
  },
};
