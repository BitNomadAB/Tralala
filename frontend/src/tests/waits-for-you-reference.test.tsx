import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { DashboardPage } from "@/features/boards/DashboardPage";
import { WAITS_ON_REFERENCE } from "@/features/boards/WaitsForYouRows";
import type { WaitingReferenceProposal } from "@/lib/types";
import { board, dashboardHandlers, summary } from "./msw/boards";
import { inboxRow } from "./msw/discussionInbox";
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

const PLATFORM = board("board-1", "Platform");
const WEBSITE = board("board-2", "Website");

/** Website's material has a proposal from a coding agent that waits for the person. */
const PROPOSAL: WaitingReferenceProposal = {
  board_id: "board-2",
  board_name: "Website",
  revision_id: "rev-4",
  revision_number: 4,
  author_name: "Coding agent",
  author_type: "agent",
  created_at: "2026-12-14T10:00:00Z",
};

function Location() {
  const location = useLocation();
  return <p data-testid="location">{location.pathname}</p>;
}

function renderDashboard(proposals: WaitingReferenceProposal[]) {
  const review = summary("loop-1", "Session expiry", {
    stage: "analysis_review",
    waiting_on: "person",
  });
  const { handlers } = dashboardHandlers(
    [PLATFORM, WEBSITE],
    { "board-1": [review], "board-2": [] },
    [inboxRow("d-1", { question: "Ship on Friday?" })],
    proposals,
  );
  server.use(...handlers);
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={AUTH}>
        <ToastProvider>
          <MemoryRouter initialEntries={["/"]}>
            <Routes>
              <Route path="/" element={<DashboardPage />} />
              <Route path="*" element={<Location />} />
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

describe("a proposal for a board's reference material in Waits for you", () => {
  it("names the board, comes after the Loops and before the discussions, and opens the material", async () => {
    const user = renderDashboard([PROPOSAL]);
    await screen.findByRole("heading", { name: "Waits for you 3" });
    const rows = within(screen.getByRole("list", { name: "Waits for you" })).getAllByRole(
      "listitem",
    );
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringContaining("Session expiry"),
      expect.stringContaining("Reference material, proposed by Coding agent"),
      expect.stringContaining("Ship on Friday?"),
    ]);
    const row = within(rows[1] ?? document.body);
    expect(row.getByText("Website")).toBeInTheDocument();
    expect(row.getByText(WAITS_ON_REFERENCE)).toBeInTheDocument();

    await user.click(row.getByRole("link", { name: "Review proposal: Website" }));
    expect(screen.getByTestId("location")).toHaveTextContent("/boards/board-2/reference");
  });

  it("has no row when no proposal waits", async () => {
    renderDashboard([]);
    await screen.findByRole("heading", { name: "Waits for you 2" });
    expect(screen.queryByRole("link", { name: /^Review proposal/ })).toBeNull();
  });
});
