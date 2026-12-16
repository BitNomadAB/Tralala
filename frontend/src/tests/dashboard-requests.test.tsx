import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { DashboardPage } from "@/features/boards/DashboardPage";
import type { Board, LoopSummary } from "@/lib/types";
import { board, dashboardHandlers, summary } from "./msw/boards";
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

/** `count` boards, each with one Loop whose analysis waits for a person's approval. */
function boardsWithReviews(count: number): {
  boards: Board[];
  summaries: Record<string, LoopSummary[]>;
} {
  const boards = Array.from({ length: count }, (_, index) =>
    board(`board-${index + 1}`, `Board ${index + 1}`),
  );
  const summaries = Object.fromEntries(
    boards.map((entry) => [
      entry.id,
      [summary(`loop-${entry.id}`, `Review on ${entry.name}`, { stage: "analysis_review" })],
    ]),
  );
  return { boards, summaries };
}

/** The dashboard over `count` boards: every request it sent once "Waits for you" stood. */
async function requestsFor(count: number): Promise<string[]> {
  const { boards, summaries } = boardsWithReviews(count);
  const { state, handlers } = dashboardHandlers(boards, summaries);
  server.use(...handlers);
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={AUTH}>
        <ToastProvider>
          <MemoryRouter>
            <DashboardPage />
          </MemoryRouter>
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
  const waits = await screen.findByRole("list", { name: "Waits for you" });
  expect(within(waits).getByText("Review on Board 1")).toBeInTheDocument();
  const sent = [...state.requests].sort();
  cleanup();
  return sent;
}

describe("the dashboard's requests", () => {
  it("are the same few with three boards or sixty, and none asks a board for its Loops", async () => {
    const few = await requestsFor(3);
    const many = await requestsFor(60);

    expect(many).toEqual(few);
    expect(few.filter((request) => request.endsWith("/loop-summaries"))).toEqual([]);
    expect(few.filter((request) => request === "GET /loops/waiting")).toHaveLength(1);
  });
});
