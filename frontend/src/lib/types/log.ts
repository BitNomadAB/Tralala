/** The installation's own log (`/api/v1/log`), read by an administrator only. */

export type LogLevel = "DEBUG" | "INFO" | "WARNING" | "ERROR";

/** How a line ended: a failure, a refusal (4xx, a missing right) or nothing wrong. */
export type LogOutcome = "error" | "refused" | "ok";

/** The columns the server sorts the log by. */
export type LogSort = "ts" | "status" | "duration_ms" | "outcome";

export type LogOrder = "asc" | "desc";

/** One frame of a stack trace, newest last as Python writes it. */
export interface LogTraceFrame {
  file: string;
  line: number;
  function: string;
}

/** A field the line has, or null when it has none. */
type Maybe<T> = T | null;

/**
 * One line of the log. A line that is not a request (a start, a cleaning) has no method, path,
 * status or duration.
 */
export interface LogRow {
  id: number;
  ts: string;
  level: LogLevel;
  outcome: LogOutcome;
  source: "server" | "web";
  event: string;
  logger: string;
  request_id: Maybe<string>;
  method: Maybe<string>;
  path: Maybe<string>;
  status: Maybe<number>;
  duration_ms: Maybe<number>;
  actor_id: Maybe<string>;
  tool: Maybe<string>;
  error_code: Maybe<string | number>;
  error_message: Maybe<string>;
  error_type: Maybe<string>;
  trace: Maybe<LogTraceFrame[]>;
  extra: Maybe<Record<string, unknown>>;
}

/** What the log holds as a whole, beside every page of it. */
export interface LogFacts {
  row_count: number;
  oldest_ts: string | null;
  keep_days: number;
  max_rows: number;
  /** The build's stamp; "unknown" when the build has none. */
  build: string;
}

/** `GET /log`'s data: the page of rows and the log's facts; the paging is in `meta`. */
export interface LogPageData {
  rows: LogRow[];
  log: LogFacts;
}

/** The filters a page of the log and its export both take. */
export interface LogFilters {
  from?: string | undefined;
  to?: string | undefined;
  outcome?: LogOutcome | undefined;
  status?: number | undefined;
  q?: string | undefined;
}

/** A page of the log: the filters, the order and where the page starts. */
export interface LogQuery extends LogFilters {
  sort?: LogSort | undefined;
  order?: LogOrder | undefined;
  limit?: number | undefined;
  offset?: number | undefined;
}

/** What an export holds: people's ids, error texts and extra fields left out, or everything. */
export type LogExportForm = "public" | "full";

/** How long the log keeps its rows, and the limits a new number must keep to. */
export interface LogSettings {
  keep_days: number;
  default_keep_days: number;
  min_days: number;
  max_days: number;
  max_rows: number;
}

/**
 * An error a page caught, as the web tells its own server (`POST /log/client-errors`): the error's
 * name and message, React's component stack, the route's pattern (`/boards/:boardId`, never the
 * address with its ids) and the web's build (`unknown` when it knows none).
 */
export interface ClientErrorReport {
  name: string;
  message: string;
  component_stack: string;
  route: string;
  build: string;
}
