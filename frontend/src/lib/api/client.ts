import type { PageMeta } from "../types";

export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly retryable: boolean;
  readonly details: unknown;
  /** The id the server logged this request under; null when no response named one. */
  readonly requestId: string | null;

  constructor(
    message: string,
    options: {
      code: string;
      status: number;
      retryable?: boolean | undefined;
      details?: unknown;
      requestId?: string | null | undefined;
    },
  ) {
    super(message);
    this.name = "ApiError";
    this.code = options.code;
    this.status = options.status;
    this.retryable = options.retryable ?? false;
    this.details = options.details;
    this.requestId = options.requestId ?? null;
  }
}

interface Envelope<T> {
  success: boolean;
  data: T;
  request_id: string;
  meta?: PageMeta;
}

interface ErrorEnvelope {
  success: false;
  error: { code: string; message: string; retryable?: boolean; details?: unknown };
  request_id: string;
}

export interface ApiResult<T> {
  data: T;
  meta?: PageMeta | undefined;
}

function readCookie(name: string): string | null {
  const match = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null;
}

/** A query parameter before it is sent; `undefined` is a parameter left out. */
export type QueryValue = string | number | boolean | undefined;

/**
 * The query string of `params`, without its `?`, in the order they are given. A parameter that is
 * `undefined` or the empty text is left out; `false` and `0` are sent.
 */
export function toQuery<T extends { readonly [K in keyof T]?: QueryValue }>(params: T): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries<QueryValue>(params)) {
    if (value !== undefined && value !== "") query.append(key, String(value));
  }
  return query.toString();
}

/**
 * A new `Idempotency-Key`: 128 random bits as hex. The server answers a request that repeats a key
 * with what the first one wrote. `crypto.randomUUID` needs a secure context, which an installation
 * served over plain HTTP is not; `getRandomValues` does not.
 */
export function newIdempotencyKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** Where every route below is served; a link to a route (a download) starts with it too. */
export const API_BASE = "/api/v1";

/**
 * Which sign-in of this tab a request belongs to: a count raised each time a session begins
 * (`beginSession`), read when the request is sent. A 401 names it in its `tralala:unauthorized`
 * event, so an answer to a request sent under an earlier sign-in, arriving after the next one began,
 * is told apart from the end of the session in force (`AuthProvider`).
 */
let session = 0;

/** A new sign-in begins: requests sent from now on belong to it. */
export function beginSession(): void {
  session += 1;
}

/** Whether a request sent under sign-in `sentIn` belongs to the session in force. */
export function inCurrentSession(sentIn: number): boolean {
  return sentIn === session;
}

/** What a `tralala:unauthorized` event carries: the sign-in the refused request was sent under. */
interface UnauthorizedDetail {
  session: number;
}

export async function request<T>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    headers?: Record<string, string>;
    /** Aborts the request, as TanStack Query does for a query nobody waits for any more. */
    signal?: AbortSignal | undefined;
  } = {},
): Promise<ApiResult<T>> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json", ...options.headers };
  if (method !== "GET" && method !== "HEAD") {
    const csrf = readCookie("tralala_csrf");
    if (csrf) headers["X-CSRF-Token"] = csrf;
  }
  let body: BodyInit | null = null;
  if (options.body instanceof Blob || options.body instanceof ArrayBuffer) {
    body = options.body as BodyInit;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  const sentIn = session;
  const response = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body,
    credentials: "include",
    signal: options.signal ?? null,
  });

  if (response.status === 204) {
    return { data: undefined as T };
  }

  const payload = (await response.json().catch(() => null)) as Envelope<T> | ErrorEnvelope | null;

  if (!response.ok || !payload?.success) {
    const error = (payload as ErrorEnvelope | null)?.error;
    if (response.status === 401) {
      window.dispatchEvent(
        new CustomEvent<UnauthorizedDetail>("tralala:unauthorized", {
          detail: { session: sentIn },
        }),
      );
    }
    throw new ApiError(error?.message ?? `Request failed (${response.status})`, {
      code: error?.code ?? `http_${response.status}`,
      status: response.status,
      retryable: error?.retryable,
      details: error?.details,
      // The envelope names it; the server's X-Request-ID header covers a body that is not JSON.
      requestId: payload?.request_id ?? response.headers.get("X-Request-ID"),
    });
  }

  return { data: payload.data, meta: payload.meta };
}

export const json = <T>(result: ApiResult<T>): T => result.data;
