import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { DashboardPage } from "@/features/boards/DashboardPage";
import { NewBoardDialog } from "@/features/boards/NewBoardDialog";
import { BoardLoopsPage } from "@/features/loops/BoardLoopsPage";
import { announcer } from "./announcer";
import { board, dashboardHandlers, loop, summary } from "./msw/boards";
import { apiPath, ok } from "./msw/envelope";
import { heldAnswers } from "./msw/held";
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

/** `page` at `url` under `path`, signed in as the member. */
function renderAt(url: string, path: string, page: ReactElement) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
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
  return userEvent.setup();
}

const PLATFORM = board("board-1", "Platform");
const WEBSITE = board("board-2", "Website");

describe("the dashboard while its answers are on their way", () => {
  it("draws the grid and Waits for you in their places and says once what loads", async () => {
    server.use(...dashboardHandlers([PLATFORM, WEBSITE]).handlers);
    const answers = heldAnswers();
    server.use(
      http.get(apiPath("/boards"), async () => {
        await answers.wait();
        return ok([PLATFORM, WEBSITE], { total: 2, limit: 50, offset: 0, has_more: false });
      }),
    );
    renderAt("/", "/", <DashboardPage />);

    await waitFor(() => expect(answers.holding()).toBeGreaterThan(0));
    expect(screen.getByText("Loading your boards…")).toBeInTheDocument();
    expect(document.querySelectorAll('[data-shape="card"]')).toHaveLength(3);
    expect(screen.queryByRole("list", { name: "Boards" })).toBeNull();
    // "Waits for you" stands as rows, quietly: no list yet, no count, no "Nothing waits".
    expect(screen.queryByRole("list", { name: "Waits for you" })).toBeNull();
    expect(screen.queryByText("Nothing waits for you.")).toBeNull();
    expect(document.querySelectorAll("[data-quiet]").length).toBeGreaterThan(0);
    await waitFor(() => expect(announcer()).toHaveTextContent("Loading your boards…"));

    answers.release();
    const tiles = await screen.findByRole("list", { name: "Boards" });
    expect(within(tiles).getByRole("link", { name: "Website" })).toBeInTheDocument();
    expect(await screen.findByText("Nothing waits for you.")).toBeInTheDocument();
    expect(screen.queryByText("Loading your boards…")).toBeNull();
  });

  it("keeps the boards found on screen while a new filter is answered, marked busy", async () => {
    const boards = [PLATFORM, { ...WEBSITE, status: "error" as const }];
    server.use(...dashboardHandlers(boards).handlers);
    const filter = heldAnswers();
    // Only a filter is held; the boards the page opens with answer at once.
    server.use(
      http.get(apiPath("/boards"), async ({ request }) => {
        const status = new URL(request.url).searchParams.get("status");
        if (!status) return undefined;
        await filter.wait();
        const found = boards.filter((entry) => entry.status === status);
        return ok(found, { total: found.length, limit: 50, offset: 0, has_more: false });
      }),
    );
    const user = renderAt("/", "/", <DashboardPage />);
    const tiles = await screen.findByRole("list", { name: "Boards" });
    expect(tiles).not.toHaveAttribute("aria-busy");

    await user.selectOptions(screen.getByRole("combobox", { name: "Filter by status" }), "active");
    await waitFor(() => expect(filter.holding()).toBeGreaterThan(0));
    // Both boards stay while the filter is on its way; nothing says they are its answer.
    const kept = screen.getByRole("list", { name: "Boards" });
    expect(within(kept).getByRole("link", { name: "Website" })).toBeInTheDocument();
    expect(kept).toHaveAttribute("aria-busy", "true");
    expect(kept.closest("[data-stale]")).toHaveAttribute("inert");
    expect(screen.queryByText("Loading your boards…")).toBeNull();
    expect(announcer()).not.toHaveTextContent(/match/);

    filter.release();
    await waitFor(() =>
      expect(within(kept).queryByRole("link", { name: "Website" })).not.toBeInTheDocument(),
    );
    expect(within(kept).getByRole("link", { name: "Platform" })).toBeInTheDocument();
    expect(kept).not.toHaveAttribute("aria-busy");
    expect(kept.closest("[data-stale]")).toBeNull();
    await waitFor(() => expect(announcer()).toHaveTextContent("1 board matches."));
  });
});

describe("the new board dialog while its lists load", () => {
  it("draws its form once every list has come, so Create appears where it stays", async () => {
    server.use(
      http.get(apiPath("/templates"), () => ok({ items: [] })),
      http.get(apiPath("/agents"), () => ok([])),
    );
    const answers = heldAnswers();
    server.use(
      http.get(apiPath("/repositories"), async () => {
        await answers.wait();
        return ok([]);
      }),
    );
    renderAt("/", "/", <NewBoardDialog open onOpenChange={() => undefined} />);

    await waitFor(() => expect(answers.holding()).toBe(1));
    const dialog = screen.getByRole("dialog", { name: "New board" });
    expect(within(dialog).getByText("Loading the choices for a new board…")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Create board" })).toBeNull();
    expect(within(dialog).queryByLabelText("Name")).toBeNull();
    expect(within(dialog).queryByText(/No agent|No board agent/)).toBeNull();

    answers.release();
    expect(await within(dialog).findByRole("button", { name: "Create board" })).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Name")).toHaveFocus();
    expect(within(dialog).getByText(/No repositories are registered yet/)).toBeInTheDocument();
  });
});

describe("the board page while the Loops' summaries load", () => {
  it("keeps each row's line and action in place, and the discussions say once what loads", async () => {
    server.use(
      http.get(apiPath("/boards/board-1"), () => ok(PLATFORM)),
      http.get(apiPath("/boards/board-1/loops"), () =>
        ok([loop("loop-1", "Session expiry", { stage: "roadmap_review" })]),
      ),
      http.get(apiPath("/agents"), () => ok([])),
      http.get(apiPath("/repositories"), () => ok([])),
    );
    const answers = heldAnswers();
    server.use(
      http.get(apiPath("/boards/board-1/loop-summaries"), async () => {
        await answers.wait();
        const row = summary("loop-1", "Session expiry", {
          stage: "roadmap_review",
          waiting_on: "person",
        });
        return ok({ board_id: "board-1", loops: [row], count: 1 });
      }),
      http.get(apiPath("/boards/board-1/discussions"), async () => {
        await answers.wait();
        return ok({ items: [], total: 0 });
      }),
    );
    renderAt("/boards/board-1", "/boards/:boardId", <BoardLoopsPage />);

    const current = await screen.findByRole("list", { name: "Current Loops" });
    await waitFor(() => expect(answers.holding()).toBe(2));
    const item = within(current).getByRole("link", { name: "Session expiry" }).closest("li");
    if (!item) throw new Error("the Loop's row is not a list item");
    expect(item.querySelectorAll('[data-quiet] [data-shape="line"]')).toHaveLength(2);
    expect(within(item).queryByRole("button")).toBeNull();
    expect(within(item).queryByText(/Waits for/)).toBeNull();
    expect(screen.getByText("Loading the open discussions…")).toBeInTheDocument();
    await waitFor(() => expect(announcer()).toHaveTextContent("Loading the open discussions…"));

    answers.release();
    expect(
      await within(item).findByText("Waits for you to approve the RoadMap"),
    ).toBeInTheDocument();
    expect(
      within(item).getByRole("button", { name: "Approve RoadMap: Session expiry" }),
    ).toBeInTheDocument();
    expect(item.querySelector("[data-quiet]")).toBeNull();
    expect(await screen.findByText(/No open discussion|no open discussion/i)).toBeInTheDocument();
  });
});
