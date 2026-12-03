import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";
import { RouteErrorBoundary } from "@/app/RouteErrorBoundary";
import { AuthContext } from "@/features/auth/useAuth";
import { api } from "@/lib/api";
import type { Actor } from "@/lib/types";
import { LocationProbe } from "./LocationProbe";
import { apiPath, failure, REQUEST_ID } from "./msw/envelope";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";
import { ADMIN, authFor } from "./renderLogPage";

const HINT = "An administrator finds this request in the log under Settings.";

/** A page whose board the server refuses with a 500, thrown to the boundary. */
function BoardPage() {
  const query = useQuery({
    queryKey: ["board", "b-1"],
    queryFn: () => api.getBoard("b-1"),
    throwOnError: true,
  });
  return <p>{query.data?.name ?? "Loading board"}</p>;
}

/** The board page inside a boundary, signed in as `actor`, beside the log's address. */
function renderFailingPage(actor: Actor) {
  server.use(
    http.get(apiPath("/boards/b-1"), () =>
      failure(500, "internal_error", "Something failed on the server"),
    ),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <AuthContext.Provider value={authFor(actor)}>
        <MemoryRouter initialEntries={["/boards/b-1"]}>
          <Routes>
            <Route element={<RouteErrorBoundary />}>
              <Route path="/boards/b-1" element={<BoardPage />} />
              <Route path="/settings/log" element={<p>The log page</p>} />
            </Route>
          </Routes>
          <LocationProbe />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

describe("the error box points at the log", () => {
  let consoleError: MockInstance<typeof console.error>;

  beforeEach(() => {
    consoleError = vi.spyOn(console, "error").mockImplementation(() => undefined);
  });

  afterEach(() => {
    consoleError.mockRestore();
  });

  it("gives an administrator a link to the log searched for the request id", async () => {
    const user = renderFailingPage(ADMIN);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(`Request id: ${REQUEST_ID}`);
    expect(alert).toHaveTextContent(HINT);
    const link = within(alert).getByRole("link", { name: "Find this in the log" });
    expect(link).toHaveAttribute("href", `/settings/log?q=${REQUEST_ID}`);

    await user.click(link);

    expect(await screen.findByText("The log page")).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Location" })).toHaveTextContent("/settings/log");
    expect(screen.getByRole("status", { name: "Query" })).toHaveTextContent(`?q=${REQUEST_ID}`);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("tells a member where an administrator finds it, without the link", async () => {
    renderFailingPage(MEMBER);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(`Request id: ${REQUEST_ID}`);
    expect(alert).toHaveTextContent(HINT);
    expect(within(alert).queryByRole("link")).not.toBeInTheDocument();
  });
});
