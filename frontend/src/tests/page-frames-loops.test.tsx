import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { http } from "msw";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { BoardLoopsPage } from "@/features/loops/BoardLoopsPage";
import { LoopPage } from "@/features/loops/LoopPage";
import { announcer } from "./announcer";
import { board, loop } from "./msw/boards";
import { ticketCard } from "./msw/cards";
import { apiPath, ok } from "./msw/envelope";
import { heldAnswers } from "./msw/held";
import { BOARD_ID, LOOP, LOOP_PATH, planningDialogHandlers } from "./msw/loops";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";
import { ticketViewHandlers } from "./msw/ticketView";

const AUTH = {
  actor: MEMBER,
  loading: false,
  login: () => Promise.resolve(MEMBER),
  logout: () => Promise.resolve(),
  refresh: () => Promise.resolve(MEMBER),
  addressForgotten: false,
  signOutLocally: () => undefined,
};

/** `page` at `url` under `path`, signed in as the member. */
function renderAt(url: string, path: string, page: ReactElement) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={AUTH}>
        <ToastProvider>
          <MemoryRouter initialEntries={[url]}>
            <Routes>
              <Route path={path} element={page} />
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("the Loop page while the Loop loads", () => {
  it("draws its frame with the tab the address names and says what loads, then the page", async () => {
    const view = ticketViewHandlers(ticketCard());
    server.use(
      ...view.handlers,
      ...planningDialogHandlers().handlers,
      http.get(apiPath(`/boards/${BOARD_ID}/loop-summaries`), () =>
        ok({ board_id: BOARD_ID, loops: [], count: 0 }),
      ),
      http.get(apiPath(`${LOOP_PATH}/notes`), () => ok({ notes: [], count: 0 })),
    );
    const answers = heldAnswers();
    server.use(
      http.get(apiPath(LOOP_PATH), async () => {
        await answers.wait();
        return ok({ ...LOOP, stage: "in_progress" });
      }),
    );
    const { container } = renderAt(
      `${LOOP_PATH}?tab=notes`,
      "/boards/:boardId/loops/:loopId",
      <LoopPage />,
    );

    await waitFor(() => expect(answers.holding()).toBe(1));
    expect(screen.getByText("Loading the Loop…")).toBeInTheDocument();
    const tabs = container.querySelector('[data-shape="tabs"]');
    expect(tabs?.textContent).toBe("KanbanPlanNotesDecisions");
    expect(tabs?.querySelector("[data-selected]")?.textContent).toBe("Notes");
    expect(screen.queryByRole("heading", { level: 1 })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Loop actions" })).not.toBeInTheDocument();
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
    await waitFor(() => expect(announcer()).toHaveTextContent("Loading the Loop…"));

    answers.release();
    expect(await screen.findByRole("heading", { level: 1, name: LOOP.name })).toBeInTheDocument();
    const tablist = screen.getByRole("tablist", { name: "Loop views" });
    expect(within(tablist).getByRole("tab", { name: "Notes" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.queryByText("Loading the Loop…")).not.toBeInTheDocument();
  });
});

describe("the board page while the board and its Loops load", () => {
  it("waits for the Loops under the one placeholder, then shows the board with its Loops", async () => {
    server.use(
      http.get(apiPath("/boards/board-1"), () => ok(board("board-1", "Platform"))),
      http.get(apiPath("/boards/board-1/loop-summaries"), () =>
        ok({ board_id: "board-1", loops: [], count: 0 }),
      ),
      http.get(apiPath("/boards/board-1/discussions"), () => ok({ items: [], total: 0 })),
      http.get(apiPath("/agents"), () => ok([])),
      http.get(apiPath("/repositories"), () => ok([])),
    );
    const answers = heldAnswers();
    server.use(
      http.get(apiPath("/boards/board-1/loops"), async () => {
        await answers.wait();
        return ok([loop("loop-1", "Checkout")]);
      }),
    );
    renderAt("/boards/board-1", "/boards/:boardId", <BoardLoopsPage />);

    await waitFor(() => expect(answers.holding()).toBe(1));
    // The board has come, but its Loops have not: the page still draws its one placeholder.
    await waitFor(() => expect(screen.getByText("Loading the board…")).toBeInTheDocument());
    expect(screen.queryByRole("heading", { level: 1 })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /New Loop/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Board actions" })).not.toBeInTheDocument();

    answers.release();
    expect(await screen.findByRole("heading", { level: 1, name: "Platform" })).toBeInTheDocument();
    const current = screen.getByRole("list", { name: "Current Loops" });
    expect(within(current).getByRole("link", { name: "Checkout" })).toBeInTheDocument();
    expect(screen.queryByText("Loading the board…")).not.toBeInTheDocument();
  });
});
