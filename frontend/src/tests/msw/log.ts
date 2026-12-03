import { delay, http } from "msw";
import type { LogFacts, LogRow, LogSettings } from "@/lib/types";
import { apiPath, failure, ok } from "./envelope";

/** A request line of the log; `overrides` changes what a test looks at. */
export function logRow(id: number, overrides: Partial<LogRow> = {}): LogRow {
  return {
    id,
    ts: `2026-12-01T10:${String(id % 60).padStart(2, "0")}:00Z`,
    level: "INFO",
    outcome: "ok",
    source: "server",
    event: "request",
    logger: "tralala.request",
    request_id: `req-${String(id)}`,
    method: "GET",
    path: `/api/v1/boards/${String(id)}`,
    status: 200,
    duration_ms: 12,
    actor_id: "admin-1",
    tool: null,
    error_code: null,
    error_message: null,
    error_type: null,
    trace: null,
    extra: null,
    ...overrides,
  };
}

/** `count` request lines, numbered from 1. */
export function logRows(count: number): LogRow[] {
  return Array.from({ length: count }, (_, index) => logRow(index + 1));
}

export const LOG_FACTS: LogFacts = {
  row_count: 1234,
  oldest_ts: "2026-11-01T08:00:00Z",
  keep_days: 30,
  max_rows: 500_000,
  build: "2334d0f1a2b3 2026-12-03",
};

export const LOG_SETTINGS: LogSettings = {
  keep_days: 30,
  default_keep_days: 30,
  min_days: 1,
  max_days: 3650,
  max_rows: 500_000,
};

/** The `keep_days` of a `PUT /log/settings` body, or null when it has none. */
async function keepDays(request: Request): Promise<number | null> {
  const body: unknown = await request.json().catch(() => null);
  if (typeof body !== "object" || body === null || !("keep_days" in body)) return null;
  return typeof body.keep_days === "number" ? body.keep_days : null;
}

/**
 * `GET /log` over `rows`, as the server pages them: `limit` from `offset`, with the paging meta.
 * It does not filter or sort; a test reads what was asked in `state.queries`. A page whose offset
 * is in `hold` never answers, so a test sees what stays on screen meanwhile; `refuse` answers 403.
 * `/log/settings` keeps the number of days: a PUT within the limits is saved and recorded in
 * `state.saved`, one outside them is refused with 422, as the server does.
 */
export function logServer(
  rows: readonly LogRow[],
  options: { hold?: readonly number[]; refuse?: boolean; facts?: LogFacts } = {},
) {
  const state = {
    queries: [] as URLSearchParams[],
    settings: { ...LOG_SETTINGS },
    saved: [] as number[],
  };
  const settingsRoute = apiPath("/log/settings");
  const settingsHandlers = [
    http.get(settingsRoute, () =>
      options.refuse
        ? failure(403, "forbidden", "Administrator role required")
        : ok(state.settings),
    ),
    http.put(settingsRoute, async ({ request }) => {
      const days = await keepDays(request);
      if (days === null || days < state.settings.min_days || days > state.settings.max_days) {
        return failure(422, "validation_error", "keep_days must be between 1 and 3650");
      }
      state.saved.push(days);
      state.settings = { ...state.settings, keep_days: days };
      return ok(state.settings);
    }),
  ];
  const handler = http.get(apiPath("/log"), async ({ request }) => {
    const params = new URL(request.url).searchParams;
    state.queries.push(params);
    if (options.refuse) return failure(403, "forbidden", "Administrator role required");
    const limit = Number(params.get("limit") ?? "50");
    const offset = Number(params.get("offset") ?? "0");
    if (options.hold?.includes(offset)) await delay("infinite");
    return ok(
      { rows: rows.slice(offset, offset + limit), log: options.facts ?? LOG_FACTS },
      { total: rows.length, limit, offset, has_more: offset + limit < rows.length },
    );
  });
  /** The query string of the last request, without the paging every request carries. */
  const last = (): string => {
    const params = new URLSearchParams(state.queries.at(-1));
    params.delete("limit");
    return params.toString();
  };
  return { state, handlers: [handler, ...settingsHandlers], last };
}
