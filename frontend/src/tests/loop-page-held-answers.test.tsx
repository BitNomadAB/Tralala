import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { http } from "msw";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { ActivityPanel } from "@/features/activity/ActivityPanel";
import { AuthContext } from "@/features/auth/useAuth";
import { LoopKanban } from "@/features/loops/LoopKanban";
import { LoopPage } from "@/features/loops/LoopPage";
import { announcer } from "./announcer";
import { summary } from "./msw/boards";
import { ticketCard } from "./msw/cards";
import { apiPath, ok } from "./msw/envelope";
import { heldAnswers } from "./msw/held";
import { kanbanHandlers } from "./msw/kanban";
import { BOARD_ID, LOOP, LOOP_ID, LOOP_PATH, planningDialogHandlers } from "./msw/loops";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";
import { COLUMNS, ticketViewHandlers } from "./msw/ticketView";
import { renderLoopPage } from "./renderLoopPage";

const AUTH = {
  actor: MEMBER,
  loading: false,
  login: () => Promise.resolve(MEMBER),
  logout: () => Promise.resolve(),
  refresh: () => Promise.resolve(MEMBER),
  addressForgotten: false,
  signOutLocally: () => undefined,
};

/** `page` signed in as the member, with the query client and the announcer. */
function renderWithin(page: ReactElement, url = LOOP_PATH) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={AUTH}>
        <ToastProvider>
          <MemoryRouter initialEntries={[url]}>
            <Routes>
              <Route path="/boards/:boardId/loops/:loopId" element={page} />
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("the Loop's header while what it decides on loads", () => {
  it("keeps the page's frame until the summary has come, then draws the button, line and panel at once", async () => {
    const row = summary(LOOP_ID, LOOP.name, {
      stage: "analysis_review",
      waiting_on: "person",
      documents: {
        info: "approved r1",
        analysis_ai: "ready_for_review r1",
        analysis: "ready_for_review r1",
        roadmap_ai: "empty",
        roadmap: "empty",
      },
      poc_decisions: { open: 2, built_on_open: 0, missing_open: 1, due: 0, answered: 0 },
    });
    server.use(
      ...ticketViewHandlers(ticketCard()).handlers,
      ...planningDialogHandlers().handlers,
      http.get(apiPath(LOOP_PATH), () => ok({ ...LOOP, stage: "analysis_review" })),
      http.get(apiPath(`${LOOP_PATH}/notes`), () => ok({ notes: [], count: 0 })),
    );
    const answers = heldAnswers();
    server.use(
      http.get(apiPath(`/boards/${BOARD_ID}/loop-summaries`), async () => {
        await answers.wait();
        return ok({ board_id: BOARD_ID, loops: [row], count: 1 });
      }),
    );
    renderWithin(<LoopPage />);

    await waitFor(() => expect(answers.holding()).toBe(1));
    // The Loop has come, but not what its header decides on: the page keeps its one placeholder.
    await waitFor(() => expect(screen.getByText("Loading the Loop…")).toBeInTheDocument());
    expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
    expect(screen.queryByRole("button", { name: "Approve analysis" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Decisions to review" })).toBeNull();
    expect(screen.queryByRole("tablist")).toBeNull();

    answers.release();
    expect(await screen.findByRole("heading", { level: 1, name: LOOP.name })).toBeInTheDocument();
    // Everything above the tabs stands with the header: nothing comes later to push the tabs.
    expect(screen.getByRole("button", { name: "Approve analysis" })).toBeInTheDocument();
    expect(screen.getByText("Waits for you to approve the analysis")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Decisions to review" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Decisions 2" })).toBeInTheDocument();
  });
});

describe("the Kanban while its cards load", () => {
  it("draws its columns in one placeholder and shows no count before the answer", async () => {
    const answers = heldAnswers();
    await renderLoopPage("", "in_progress", {}, [
      http.get(apiPath(`${LOOP_PATH}/cards`), async () => {
        await answers.wait();
        return ok([]);
      }),
    ]);

    await waitFor(() => expect(answers.holding()).toBe(COLUMNS.length));
    expect(screen.getByText("Loading the Kanban…")).toBeInTheDocument();
    expect(document.querySelectorAll('[data-shape="column"]')).toHaveLength(COLUMNS.length);
    expect(screen.queryByRole("region", { name: "Column Backlog" })).toBeNull();
    expect(screen.queryByText("Drop cards here")).toBeNull();
    expect(screen.queryByRole("button", { name: "Add card" })).toBeNull();
    await waitFor(() => expect(announcer()).toHaveTextContent("Loading the Kanban…"));

    answers.release();
    const backlog = await screen.findByRole("region", { name: "Column Backlog" });
    expect(within(backlog).getByRole("heading", { level: 2 })).toHaveTextContent(/^Backlog0$/);
    expect(within(backlog).getByText("Drop cards here")).toBeInTheDocument();
    expect(screen.queryByText("Loading the Kanban…")).toBeNull();
  });

  it("keeps a column added later without a count until its own cards have come", () => {
    const kanban = (pending: ReadonlySet<string>) => (
      <QueryClientProvider client={new QueryClient()}>
        <ToastProvider>
          <LoopKanban
            boardId={BOARD_ID}
            loopId={LOOP_ID}
            lists={COLUMNS}
            cardsByList={{}}
            pendingLists={pending}
            matchingIds={null}
            readOnly={false}
            onOpenCard={() => undefined}
            onListsChanged={() => undefined}
            onCardsChanged={() => undefined}
          >
            {null}
          </LoopKanban>
        </ToastProvider>
      </QueryClientProvider>
    );
    const { rerender } = render(kanban(new Set()));
    rerender(kanban(new Set(["list-2"])));

    const progress = screen.getByRole("region", { name: "Column In Progress" });
    expect(within(progress).getByRole("heading", { level: 2 })).toHaveTextContent(/^In Progress$/);
    expect(within(progress).queryByText("Drop cards here")).toBeNull();
    expect(progress.querySelector('[data-quiet] [data-shape="line"]')).not.toBeNull();
    // The other columns keep what they showed; nothing speaks for one column.
    const backlog = screen.getByRole("region", { name: "Column Backlog" });
    expect(within(backlog).getByText("Drop cards here")).toBeInTheDocument();
    expect(screen.queryByText("Loading the Kanban…")).toBeNull();
  });
});

describe("filtering the Kanban while the search is answered", () => {
  it("keeps what the columns show, says they are busy, and counts only the new answer", async () => {
    const kanban = {
      lists: [...COLUMNS],
      cards: [
        ticketCard({ id: "card-1", title: "Rotate the signing key" }),
        ticketCard({ id: "card-2", title: "Expire idle sessions" }),
      ],
      writes: [],
    };
    const first = heldAnswers();
    const { user } = await renderLoopPage("", "in_progress", {}, kanbanHandlers(kanban));
    server.use(
      http.get(apiPath(`${LOOP_PATH}/search`), async ({ request }) => {
        await first.wait();
        const words = new URL(request.url).searchParams.get("q") ?? "";
        return ok(kanban.cards.filter((card) => card.title.toLowerCase().includes(words)));
      }),
    );
    const backlog = await screen.findByRole("region", { name: "Column Backlog" });
    const columns = screen.getByRole("region", { name: "Loop Kanban columns" });
    const field = screen.getByRole("textbox", { name: "Filter tickets" });

    await user.type(field, "rotate");
    await waitFor(() => expect(first.holding()).toBeGreaterThan(0));
    // Every card stays while the first answer is on its way; no count, the columns are busy.
    expect(within(backlog).getByText("Expire idle sessions")).toBeInTheDocument();
    expect(within(backlog).getByText("Rotate the signing key")).toBeInTheDocument();
    expect(columns).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByText(/Tickets? match/)).toBeNull();

    first.release();
    expect(await screen.findByText("1 Ticket matches")).toBeVisible();
    expect(within(backlog).queryByText("Expire idle sessions")).toBeNull();
    expect(columns).not.toHaveAttribute("aria-busy");

    const second = heldAnswers();
    server.use(
      http.get(apiPath(`${LOOP_PATH}/search`), async () => {
        await second.wait();
        return ok([]);
      }),
    );
    await user.type(field, " the backup");
    await waitFor(() => expect(second.holding()).toBeGreaterThan(0));
    // The matches of "rotate" stay on screen, but their count is not said for the new words.
    expect(within(backlog).getByText("Rotate the signing key")).toBeInTheDocument();
    expect(screen.queryByText("1 Ticket matches")).toBeNull();
    expect(columns).toHaveAttribute("aria-busy", "true");

    second.release();
    expect(await screen.findByText("No Tickets match")).toBeVisible();
    expect(within(backlog).queryByText("Rotate the signing key")).toBeNull();
  });
});

describe("the board's activity while it loads", () => {
  it("draws its rows and says once what loads, then the activity", async () => {
    const answers = heldAnswers();
    server.use(
      http.get(apiPath(`/boards/${BOARD_ID}/activity`), async () => {
        await answers.wait();
        return ok([], { total: 0, limit: 50, offset: 0, has_more: false });
      }),
    );
    renderWithin(<ActivityPanel boardId={BOARD_ID} onClose={() => undefined} />);

    await waitFor(() => expect(answers.holding()).toBe(1));
    const panel = screen.getByRole("complementary", { name: "Board activity" });
    expect(within(panel).getByText("Loading the board's activity…")).toBeInTheDocument();
    expect(within(panel).queryByText("No activity yet.")).toBeNull();

    answers.release();
    expect(await within(panel).findByText("No activity yet.")).toBeInTheDocument();
  });
});
