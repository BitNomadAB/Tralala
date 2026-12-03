import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import type { ReactElement } from "react";
import { Link, MemoryRouter, Outlet, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";
import { CLIENT_ERROR_LIMITS, clientErrorReport, reportCaughtError } from "@/app/errorReporting";
import { RouteErrorBoundary } from "@/app/RouteErrorBoundary";
import { ApiError } from "@/lib/api";
import { apiPath, failure } from "./msw/envelope";
import { server } from "./msw/server";

const BOARD = "2d7d760c-8bb9-4ad3-90b5-7b763a30bae2";

function Thrower({ error }: { error: unknown }): ReactElement {
  throw error;
}

function Layout() {
  return (
    <>
      <nav>
        <Link to="/api-error">API error</Link>
        <Link to="/broken">Broken page</Link>
      </nav>
      <Outlet />
    </>
  );
}

/** A layout and two pages that throw, each inside a boundary, with main.tsx's root handler. */
function renderApp(path: string, broken: unknown, apiError?: ApiError) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<Layout />}>
            <Route element={<RouteErrorBoundary />}>
              <Route path="/api-error" element={<Thrower error={apiError} />} />
              <Route path="/broken" element={<Thrower error={broken} />} />
            </Route>
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
    { onCaughtError: reportCaughtError },
  );
}

interface Received {
  body: unknown;
  csrf: string | null;
}

/** Records every report the server receives and answers each with `answer`. */
function reports(answer: () => Response = () => new HttpResponse(null, { status: 204 })) {
  const received: Received[] = [];
  server.use(
    http.post(apiPath("/log/client-errors"), async ({ request }) => {
      received.push({ body: await request.json(), csrf: request.headers.get("X-CSRF-Token") });
      return answer();
    }),
  );
  return received;
}

describe("errors a page caught reach the installation's log", () => {
  let consoleError: MockInstance<typeof console.error>;

  beforeEach(() => {
    consoleError = vi.spyOn(console, "error").mockImplementation(() => undefined);
    // The browser's address, which the report names by its route's pattern.
    window.history.replaceState(null, "", `/boards/${BOARD}?tab=plan#top`);
    document.cookie = "tralala_csrf=csrf-1; path=/";
  });

  afterEach(() => {
    consoleError.mockRestore();
    window.history.replaceState(null, "", "/");
    document.cookie = "tralala_csrf=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  });

  it("sends a caught error with the route's pattern and the CSRF header", async () => {
    const received = reports();
    renderApp("/broken", new TypeError("board.lists is undefined"));

    await waitFor(() => {
      expect(received).toHaveLength(1);
    });
    expect(received[0]?.csrf).toBe("csrf-1");
    expect(received[0]?.body).toEqual({
      name: "TypeError",
      message: "board.lists is undefined",
      component_stack: expect.stringContaining("Thrower") as unknown,
      route: "/boards/:boardId",
      build: "unknown",
    });
    expect(screen.getByRole("alert")).toHaveTextContent("This page could not be shown");
    expect(consoleError).toHaveBeenCalledTimes(1);
  });

  it("sends no API error, only the error after it", async () => {
    const user = userEvent.setup();
    const received = reports();
    const apiError = new ApiError("Board not found", { code: "not_found", status: 404 });
    renderApp("/api-error", new RangeError("Invalid time value"), apiError);
    expect(screen.getByRole("alert")).toHaveTextContent("Board not found");

    await user.click(screen.getByRole("link", { name: "Broken page" }));

    await waitFor(() => {
      expect(received).toHaveLength(1);
    });
    expect(received[0]?.body).toMatchObject({ name: "RangeError", message: "Invalid time value" });
  });

  it.each([
    ["a refusal", () => failure(429, "web_errors_limited", "Too many errors reported")],
    ["a server error", () => failure(500, "internal_error", "Internal error")],
    ["a network failure", () => HttpResponse.error()],
  ])("shows nothing new and reports nothing more after %s", async (_name, answer) => {
    const received = reports(answer);
    renderApp("/broken", new TypeError("board.lists is undefined"));

    await waitFor(() => {
      expect(received).toHaveLength(1);
    });
    expect(screen.getByRole("alert")).toHaveTextContent("This page could not be shown");
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(consoleError).toHaveBeenCalledTimes(1);
  });

  it("never raises for a thrown value whose text cannot be read", () => {
    const received = reports();
    const unreadable: unknown = Object.create(null);

    expect(() => {
      reportCaughtError(unreadable, { componentStack: "" });
    }).not.toThrow();
    expect(consoleError).toHaveBeenCalledTimes(1);
    expect(received).toHaveLength(0);
  });
});

describe("the report", () => {
  it("cuts every field to what the server takes", () => {
    const error = new Error("m".repeat(CLIENT_ERROR_LIMITS.message + 10));
    error.name = "N".repeat(CLIENT_ERROR_LIMITS.name + 10);
    const report = clientErrorReport(error, "s".repeat(20_000), `/boards/${BOARD}`);

    expect(report.name).toHaveLength(CLIENT_ERROR_LIMITS.name);
    expect(report.message).toHaveLength(CLIENT_ERROR_LIMITS.message);
    expect(report.component_stack).toHaveLength(CLIENT_ERROR_LIMITS.component_stack);
    expect(report.route).toBe("/boards/:boardId");
    expect(report.build).toBe("unknown");
  });

  it("names a thrown value that is no Error by its type", () => {
    expect(clientErrorReport("boom", "", "/")).toMatchObject({
      name: "string",
      message: "boom",
      route: "/",
    });
  });
});
