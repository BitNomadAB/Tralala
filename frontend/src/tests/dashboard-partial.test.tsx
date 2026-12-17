import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { http } from "msw";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { DashboardPage } from "@/features/boards/DashboardPage";
import type { Board } from "@/lib/types";
import { board, dashboardHandlers } from "./msw/boards";
import { apiPath, ok } from "./msw/envelope";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";

const AUTH = {
  actor: MEMBER,
  loading: false,
  login: () => Promise.resolve(MEMBER),
  logout: () => Promise.resolve(),
  refresh: () => Promise.resolve(MEMBER),
  addressForgotten: false,
  signOutLocally: () => undefined,
};

function boards(count: number): Board[] {
  return Array.from({ length: count }, (_, index) =>
    board(`board-${index + 1}`, `Board ${index + 1}`),
  );
}

/** The dashboard over a server that answers the first 50 of `all` boards and counts them all. */
function renderDashboard(all: Board[]) {
  server.use(...dashboardHandlers(all).handlers);
  server.use(
    http.get(apiPath("/boards"), () =>
      ok(all.slice(0, 50), {
        total: all.length,
        limit: 50,
        offset: 0,
        has_more: all.length > 50,
      }),
    ),
  );
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <AuthContext.Provider value={AUTH}>
        <ToastProvider>
          <MemoryRouter>
            <DashboardPage />
          </MemoryRouter>
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("the dashboard's board list", () => {
  it("says how many boards it shows of how many there are when the list is cut", async () => {
    renderDashboard(boards(60));
    expect(await screen.findByText("50 of 60 boards are shown.")).toBeInTheDocument();
  });

  it("says nothing more when every board is shown", async () => {
    renderDashboard(boards(3));
    await screen.findByRole("link", { name: "Board 3" });
    expect(screen.queryByText(/boards are shown/)).toBeNull();
  });
});
