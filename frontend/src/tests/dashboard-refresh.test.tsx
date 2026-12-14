import { focusManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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

/** A Loop whose analysis waits for a person's approval. */
const REVIEW = summary("loop-1", "Session expiry", {
  stage: "analysis_review",
  waiting_on: "person",
  documents: {
    info: "approved r1",
    analysis_ai: "ready_for_review r1",
    analysis: "ready_for_review r1",
    roadmap_ai: "empty",
    roadmap: "empty",
  },
});

/** Renders the dashboard over `boards` and `summaries`, which a test changes to move the server. */
function renderDashboard(boards: Board[], summaries: Record<string, LoopSummary[]>) {
  const { state, handlers } = dashboardHandlers(boards, summaries);
  server.use(...handlers);
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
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
  /** How many times the boards and their Loops have been read so far. */
  const reads = () =>
    state.requests.filter(
      (request) => request === "GET /boards" || request.endsWith("/loop-summaries"),
    ).length;
  return { reads };
}

async function later(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe("the dashboard follows the server", () => {
  beforeEach(() => {
    // Fake time that also moves on its own, so the page can load; the tests then jump ahead.
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    focusManager.setFocused(undefined);
    vi.useRealTimers();
  });

  it("shows a Loop that came to wait for the person at the next read 30 s later", async () => {
    const summaries: Record<string, LoopSummary[]> = { "board-1": [] };
    const { reads } = renderDashboard([board("board-1", "Platform")], summaries);
    expect(await screen.findByText("Nothing waits for you.")).toBeInTheDocument();
    const before = reads();

    summaries["board-1"] = [REVIEW];
    await later(2_000);
    expect(reads()).toBe(before);
    await later(30_000);

    const waits = await screen.findByRole("list", { name: "Waits for you" });
    expect(within(waits).getByText("Session expiry")).toBeInTheDocument();
  });

  it("shows a board made elsewhere at the next read", async () => {
    const boards = [board("board-1", "Platform")];
    renderDashboard(boards, {});
    const tiles = await screen.findByRole("list", { name: "Boards" });
    expect(within(tiles).getByRole("link", { name: "Platform" })).toBeInTheDocument();

    boards.push(board("board-2", "Website"));
    await later(30_000);

    await waitFor(() =>
      expect(within(tiles).getByRole("link", { name: "Website" })).toBeInTheDocument(),
    );
  });

  it("reads nothing while the tab is hidden", async () => {
    const { reads } = renderDashboard([board("board-1", "Platform")], { "board-1": [] });
    expect(await screen.findByText("Nothing waits for you.")).toBeInTheDocument();
    const before = reads();

    act(() => focusManager.setFocused(false));
    await later(90_000);

    expect(reads()).toBe(before);
  });
});
