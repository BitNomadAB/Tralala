import { QueryErrorResetBoundary } from "@tanstack/react-query";
import { Component, Suspense, useContext, useEffect, useRef, type ReactNode } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { AuthContext } from "@/features/auth/useAuth";
import { ApiError } from "@/lib/api";
import { isReloadingForStaleChunk } from "./chunkLoading";
import { PagePending, SignInPending } from "./PagePending";
import { usePageTitle } from "./usePageTitle";

/**
 * A layout route that renders the matched child route inside an error boundary. App.tsx places one
 * at each level of the route tree, so every route element is covered by construction: a page that
 * throws while rendering is replaced by a fallback, and the layout around it stays mounted.
 *
 * The boundary sits inside a `QueryErrorResetBoundary`, so "Try again" also resets the queries below
 * it that threw (`throwOnError`): they fetch again instead of throwing their cached error at once.
 * Logging happens at the root, in `reportCaughtError`.
 *
 * Pages are lazy (`lazyPage`), so the boundary also holds the `Suspense` that shows while a page's
 * chunk loads, and catches the import's error if the chunk cannot be loaded. What it shows is the
 * frame of what loads: a page's (`PagePending`) inside the layout, the sign-in card
 * (`SignInPending`) at the top level, where only the login and enrol pages are lazy. React Router
 * puts a navigation in a transition, so on an ordinary navigation the page that was shown stays
 * until the next one's chunk is there; the frame shows on a cold load and when a boundary is new
 * (the layout's, after the sign-in).
 */
export function RouteErrorBoundary({ pending = "page" }: { pending?: "page" | "sign-in" }) {
  const location = useLocation();
  return (
    <QueryErrorResetBoundary>
      {({ reset }) => (
        <ErrorBoundary resetKey={location.key} onReset={reset}>
          <Suspense fallback={pending === "sign-in" ? <SignInPending /> : <PagePending />}>
            <Outlet />
          </Suspense>
        </ErrorBoundary>
      )}
    </QueryErrorResetBoundary>
  );
}

interface ErrorBoundaryProps {
  children: ReactNode;
  /** New on every navigation; a change clears a caught error, as React Router's own boundary does. */
  resetKey: string;
  /** Runs before the children render again. */
  onReset: () => void;
}

type ErrorBoundaryState = { failed: false } | { failed: true; error: unknown };

class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  override state: ErrorBoundaryState = { failed: false };

  static getDerivedStateFromError(error: unknown): ErrorBoundaryState {
    return { failed: true, error };
  }

  override componentDidUpdate(
    previousProps: ErrorBoundaryProps,
    previousState: ErrorBoundaryState,
  ) {
    // Only an error caught before this navigation is cleared. When the navigation itself led to the
    // throwing page, clearing it now would render that page, and catch its error, a second time.
    if (previousState.failed && previousProps.resetKey !== this.props.resetKey) {
      this.reset();
    }
  }

  private readonly reset = () => {
    this.props.onReset();
    this.setState({ failed: false });
  };

  override render() {
    if (this.state.failed) {
      return <RouteErrorFallback error={this.state.error} onRetry={this.reset} />;
    }
    return this.props.children;
  }
}

function reloadPage() {
  window.location.reload();
}

function RouteErrorFallback({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  if (isReloadingForStaleChunk(error)) {
    // Not an error to report: the page's chunk is gone after an upgrade and the tab is reloading
    // (chunkLoading.ts). No "Try again": React keeps a failed lazy import, so it would fail again.
    // The note stands over the page's frame, which the reloaded page draws again in the same place.
    return (
      <div className="flex flex-col gap-6">
        <div role="status" className="card-surface flex w-full max-w-md flex-col gap-3 p-6">
          <h1 className="text-lg font-semibold text-[var(--foreground)]">
            Loading the new version
          </h1>
          <p className="text-sm text-[var(--muted-foreground)]">
            Tralala was updated after this page was opened, so the page is reloading.
          </p>
          <div className="flex gap-2">
            <Button variant="outline" onClick={reloadPage}>
              Reload page
            </Button>
          </div>
        </div>
        <PagePending />
      </div>
    );
  }
  return <PageErrorAlert error={error} onRetry={onRetry} />;
}

function PageErrorAlert({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const heading = useRef<HTMLHeadingElement>(null);
  usePageTitle({ page: "error" });
  // The page the person expected is gone, so focus moves to what says why, as on a new page.
  useEffect(() => {
    heading.current?.focus();
  }, []);
  const apiError = error instanceof ApiError ? error : null;
  return (
    <div className="flex justify-center px-4 py-12">
      <div role="alert" className="card-surface flex w-full max-w-md flex-col gap-3 p-6">
        <h1 ref={heading} tabIndex={-1} className="text-lg font-semibold text-[var(--foreground)]">
          This page could not be shown
        </h1>
        <p className="text-sm text-[var(--muted-foreground)]">
          {apiError ? apiError.message : "Something went wrong while showing it."}
        </p>
        {apiError?.requestId ? <RequestInLog requestId={apiError.requestId} /> : null}
        <div className="flex gap-2">
          <Button onClick={onRetry}>Try again</Button>
          <Button variant="outline" onClick={reloadPage}>
            Reload page
          </Button>
        </div>
      </div>
    </div>
  );
}

/** The log page's address that selects the lines of one request. */
function logSearchPath(requestId: string): string {
  return `/settings/log?${new URLSearchParams({ q: requestId }).toString()}`;
}

/**
 * The request id and where its line is: an administrator finds it in the log under Settings, and
 * for an administrator the link opens the log searched for this id. The boundary reads the context
 * itself rather than through `useAuth`, so a fallback outside the provider still renders.
 */
function RequestInLog({ requestId }: { requestId: string }) {
  const isAdmin = useContext(AuthContext)?.actor?.role === "admin";
  return (
    <div className="flex flex-col gap-1 text-xs text-[var(--muted-foreground)]">
      <p className="m-0">
        Request id: <code className="font-mono select-all">{requestId}</code>
      </p>
      <p className="m-0">An administrator finds this request in the log under Settings.</p>
      {isAdmin ? (
        <Link className="self-start text-sm underline" to={logSearchPath(requestId)}>
          Find this in the log
        </Link>
      ) : null}
    </div>
  );
}
