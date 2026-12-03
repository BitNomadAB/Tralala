import type { RootOptions } from "react-dom/client";
import { api, ApiError } from "@/lib/api";
import type { ClientErrorReport } from "@/lib/types";
import { isReloadingForStaleChunk } from "./chunkLoading";
import { routePattern } from "./routePatterns";

/** The longest text the server takes in each field (`schemas/log.py`); the web cuts to them. */
export const CLIENT_ERROR_LIMITS = {
  name: 200,
  message: 4000,
  component_stack: 16_000,
  route: 300,
  build: 100,
} as const;

/** What the web says of its build when it was built without a stamp. */
export const BUILD_UNKNOWN = "unknown";

/** The build the web was stamped with at `pnpm build` (`VITE_TRALALA_BUILD`), or `unknown`. */
function webBuild(): string {
  const stamped: unknown = import.meta.env.VITE_TRALALA_BUILD;
  return typeof stamped === "string" && stamped.trim() !== "" ? stamped.trim() : BUILD_UNKNOWN;
}

/** The error's name and message; a thrown value that is no Error is named by its type. */
function nameAndMessage(error: unknown): { name: string; message: string } {
  if (error instanceof Error) return { name: error.name || "Error", message: error.message };
  return { name: typeof error, message: String(error) };
}

/**
 * The report of `error` caught on `pathname`: the route's pattern rather than the address, and
 * every field cut to what the server takes, so it is never refused for its length.
 */
export function clientErrorReport(
  error: unknown,
  componentStack: string,
  pathname: string,
): ClientErrorReport {
  const { name, message } = nameAndMessage(error);
  const cut = (text: string, limit: number) => text.slice(0, limit);
  return {
    name: cut(name, CLIENT_ERROR_LIMITS.name),
    message: cut(message, CLIENT_ERROR_LIMITS.message),
    component_stack: cut(componentStack, CLIENT_ERROR_LIMITS.component_stack),
    route: cut(routePattern(pathname), CLIENT_ERROR_LIMITS.route),
    build: cut(webBuild(), CLIENT_ERROR_LIMITS.build),
  };
}

/**
 * Tells the installation's own server, and nobody else, about `error`. Nothing here raises, shows
 * anything or reports itself: a report that cannot be built or sent is dropped.
 */
function sendReport(error: unknown, componentStack: string): void {
  try {
    const report = clientErrorReport(error, componentStack, window.location.pathname);
    api.reportClientError(report).catch(() => undefined);
  } catch {
    // A value whose text cannot be read; the console has the error already.
  }
}

/**
 * The root's `onCaughtError` (main.tsx): React calls it once for every error an error boundary
 * caught, so each one reaches the console exactly once and the installation's log once. React 19
 * already logs caught errors by default; a boundary that also logged in `componentDidCatch` would
 * print every error twice.
 *
 * An `ApiError` is neither logged nor sent: it is the server's answer, logged by the server under
 * the request id the fallback shows. Nor is a page chunk the tab is reloading for after an upgrade
 * (chunkLoading.ts); one that still fails after that reload is logged like any other error.
 */
export const reportCaughtError: NonNullable<RootOptions["onCaughtError"]> = (error, errorInfo) => {
  if (error instanceof ApiError || isReloadingForStaleChunk(error)) return;
  const componentStack = errorInfo.componentStack ?? "";
  console.error(error, componentStack);
  sendReport(error, componentStack);
};
