import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { BoardLoopsPage } from "@/features/loops/BoardLoopsPage";
import type { Board, Loop, LoopSummary } from "@/lib/types";
import { board, loop, summary } from "./msw/boards";
import { apiPath, ok } from "./msw/envelope";
import { NOW } from "./msw/loops";
import { server } from "./msw/server";

function Location() {
  const location = useLocation();
  return <p data-testid="location">{location.pathname + location.search}</p>;
}

const PLATFORM = board("board-1", "Platform", { description: "The shared services" });

function renderBoard(shown: Board, loops: Loop[], summaries: LoopSummary[]) {
  server.use(
    http.get(apiPath("/boards/board-1"), () => ok(shown)),
    http.get(apiPath("/boards/board-1/loops"), () => ok(loops)),
    http.get(apiPath("/boards/board-1/loop-summaries"), () =>
      ok({ board_id: "board-1", loops: summaries, count: summaries.length }),
    ),
    http.get(apiPath("/boards/board-1/discussions"), () => ok({ items: [], total: 0 })),
    http.get(apiPath("/agents"), () => ok([])),
    http.get(apiPath("/repositories"), () => ok([])),
  );
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/boards/board-1"]}>
          <Routes>
            <Route path="/boards/:boardId" element={<BoardLoopsPage />} />
            <Route path="*" element={<Location />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

const REVIEW = loop("loop-1", "Session expiry", { stage: "roadmap_review" });
const DRAFT = loop("loop-2", "Checkout", { stage: "draft" });
const DELIVERY = loop("loop-3", "Search", {
  stage: "in_progress",
  progress: { ticket_total: 4, ticket_completed: 1, ticket_archived_incomplete: 0 },
});
const DONE = loop("loop-4", "Login", { stage: "completed", completed_at: NOW });

const SUMMARIES = [
  summary("loop-1", "Session expiry", { stage: "roadmap_review", waiting_on: "person" }),
  summary("loop-2", "Checkout"),
  summary("loop-3", "Search", {
    stage: "in_progress",
    waiting_on: "person",
    tickets: { needs_input: 1, needs_person: 1, total: 4, completed: 1 },
  }),
];

/** The list item of the Loop called `name`. */
function row(list: HTMLElement, name: string) {
  const link = within(list).getByRole("link", { name });
  return within(link.closest("li") ?? list);
}

describe("the board page", () => {
  it("shows the board's name and description, and its Loops as rows with stage and next action", async () => {
    const user = renderBoard(PLATFORM, [REVIEW, DRAFT, DELIVERY, DONE], SUMMARIES);

    expect(await screen.findByRole("heading", { name: "Platform", level: 1 })).toBeVisible();
    expect(screen.getByText("The shared services")).toBeInTheDocument();
    const current = await screen.findByRole("list", { name: "Current Loops" });
    expect(within(current).getAllByRole("listitem")).toHaveLength(3);

    const review = row(current, "Session expiry");
    expect(review.getByText("K-loop-1")).toBeInTheDocument();
    expect(review.getByText("Planning")).toBeInTheDocument();
    expect(await review.findByText("Waits for you to approve the RoadMap")).toBeInTheDocument();

    const draft = row(current, "Checkout");
    expect(draft.getByText("Draft")).toBeInTheDocument();
    expect(draft.getByText("Waits for its Info")).toBeInTheDocument();
    expect(draft.getByRole("button", { name: "Write Info: Checkout" })).toBeInTheDocument();

    const delivery = row(current, "Search");
    expect(delivery.getByText("In progress")).toBeInTheDocument();
    expect(delivery.getByText("Waits for your answer on 1 Ticket")).toBeInTheDocument();
    expect(delivery.getByText("1 of 4 Tickets done")).toBeInTheDocument();

    // The row's name opens the Loop page; the button opens it on the tab the action needs.
    expect(within(current).getByRole("link", { name: "Search" })).toHaveAttribute(
      "href",
      "/boards/board-1/loops/loop-3",
    );
    await user.click(review.getByRole("button", { name: "Approve RoadMap: Session expiry" }));
    expect(screen.getByTestId("location")).toHaveTextContent(
      "/boards/board-1/loops/loop-1?tab=plan",
    );
  });

  it("marks a Loop without a plan in its row, in progress and waiting to be closed", async () => {
    const fast = loop("loop-5", "Small fixes", {
      stage: "in_progress",
      without_plan: true,
      progress: { ticket_total: 2, ticket_completed: 2, ticket_archived_incomplete: 0 },
    });
    const closed = loop("loop-6", "Typos", {
      stage: "completed",
      completed_at: NOW,
      without_plan: true,
    });
    const rows = [
      ...SUMMARIES,
      summary("loop-5", "Small fixes", {
        stage: "in_progress",
        without_plan: true,
        tickets: { total: 2, completed: 2 },
      }),
    ];
    const user = renderBoard(PLATFORM, [DELIVERY, fast, closed], rows);

    const current = await screen.findByRole("list", { name: "Current Loops" });
    const row = within((await within(current).findByText("Small fixes")).closest("li") ?? current);
    expect(row.getByText("In progress")).toBeInTheDocument();
    expect(row.getByText("Without a plan")).toBeInTheDocument();
    expect(await row.findByText("Waits for you to close the Loop")).toBeInTheDocument();
    expect(row.getByText("2 of 2 Tickets done")).toBeInTheDocument();
    // A Loop with a plan carries no such mark.
    expect(within(current).getAllByText("Without a plan")).toHaveLength(1);

    // Closed, it keeps its mark among the completed Loops.
    const finished = screen.getByRole("list", { name: "Completed Loops", hidden: true });
    expect(within(finished).getByText("Without a plan")).toBeInTheDocument();

    await user.click(row.getByRole("button", { name: "Close Loop: Small fixes" }));
    expect(screen.getByTestId("location")).toHaveTextContent("/boards/board-1/loops/loop-5");
  });

  it("lists under Ready to verify exactly the Loops the server says a quick close is open for", async () => {
    const fast = { ...PLATFORM, workflow_mode: "fasttrack" as const };
    const open = { stage: "in_progress" } as const;
    renderBoard(
      fast,
      [loop("loop-5", "Offered", open), loop("loop-6", "Withheld", open)],
      [
        // Counters that look unfinished, yet the server offers the close.
        summary("loop-5", "Offered", {
          stage: "in_progress",
          waiting_on: "anyone",
          person_action: null,
          can_quick_close: true,
          tickets: { ready: 1, total: 2, completed: 1 },
        }),
        // Every Ticket done, yet the server withholds it.
        summary("loop-6", "Withheld", {
          stage: "in_progress",
          person_action: "accept_work",
          can_quick_close: false,
          tickets: { total: 2, completed: 2 },
        }),
      ],
    );

    const ready = await screen.findByRole("list", { name: "Ready to verify" });
    expect(within(ready).getByRole("link", { name: "Offered" })).toBeInTheDocument();
    expect(within(ready).queryByRole("link", { name: "Withheld" })).toBeNull();
  });

  it("folds completed Loops under a collapsed Completed (N), and the agents and repositories", async () => {
    renderBoard(PLATFORM, [DRAFT, DONE], SUMMARIES);

    const completed = (await screen.findByText("Completed (1)")).closest("details");
    expect(completed).not.toBeNull();
    expect(completed).not.toHaveAttribute("open");
    const finished = within(completed ?? document.body).getByRole("list", {
      name: "Completed Loops",
    });
    const done = row(finished, "Login");
    expect(done.getByText("Completed")).toBeInTheDocument();
    expect(done.queryByRole("button")).toBeNull();

    const context = screen.getByText("Agents and repositories").closest("details");
    expect(context).not.toHaveAttribute("open");
    expect(within(context ?? document.body).getByText("any enabled agent")).toBeInTheDocument();
  });

  it("says how many Tickets a completed or cancelled Loop ended without, only when there are any", async () => {
    const left = loop("loop-6", "Exports", {
      stage: "completed",
      completed_at: NOW,
      progress: { ticket_total: 5, ticket_completed: 2, ticket_archived_incomplete: 1 },
    });
    const dropped = loop("loop-7", "Imports", {
      stage: "cancelled",
      cancelled_at: NOW,
      progress: { ticket_total: 1, ticket_completed: 0, ticket_archived_incomplete: 0 },
    });
    const whole = loop("loop-8", "Reports", {
      stage: "completed",
      completed_at: NOW,
      progress: { ticket_total: 3, ticket_completed: 2, ticket_archived_incomplete: 1 },
    });
    renderBoard(PLATFORM, [DELIVERY, left, dropped, whole], SUMMARIES);

    await screen.findByText("Completed (3)");
    const finished = screen.getByRole("list", { name: "Completed Loops", hidden: true });
    expect(
      row(finished, "Exports").getByText("2 of 5 Tickets done · 2 not done"),
    ).toBeInTheDocument();
    expect(
      row(finished, "Imports").getByText("0 of 1 Ticket done · 1 not done"),
    ).toBeInTheDocument();
    // Every Ticket was done or archived: no count of zero.
    expect(row(finished, "Reports").getByText("2 of 3 Tickets done")).toBeInTheDocument();
    expect(row(finished, "Reports").queryByText(/not done/)).toBeNull();
    // An open Loop's open Tickets are not "not done".
    const current = screen.getByRole("list", { name: "Current Loops" });
    expect(row(current, "Search").getByText("1 of 4 Tickets done")).toBeInTheDocument();
    expect(row(current, "Search").queryByText(/not done/)).toBeNull();
  });

  it("wraps the board's name and puts Current Loops one heading level under it", async () => {
    renderBoard(PLATFORM, [DRAFT], SUMMARIES);

    const title = await screen.findByRole("heading", { name: "Platform", level: 1 });
    expect(title).not.toHaveClass("truncate");
    expect(title).toHaveClass("break-words");
    expect(screen.getByRole("heading", { name: /^Current Loops/, level: 2 })).toBeInTheDocument();
  });

  it("opens today's New Loop dialog from the primary button", async () => {
    const user = renderBoard(PLATFORM, [DRAFT], SUMMARIES);

    await user.click(await screen.findByRole("button", { name: "New Loop" }));
    const dialog = await screen.findByRole("dialog", { name: "New Loop" });
    expect(within(dialog).getByLabelText("Name")).toBeInTheDocument();
    // The name only: the goal is written into Info on the Loop's page.
    expect(within(dialog).queryByLabelText("Broad goal")).toBeNull();
    expect(within(dialog).getByText(/Its goal goes into Info/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Create Loop" })).toBeDisabled();
  });

  it("says a board without Loops has none yet, with New Loop beside it", async () => {
    const user = renderBoard(PLATFORM, [], []);

    expect(
      await screen.findByText("No Loops yet. A Loop starts with its Info: what you want and why."),
    ).toBeInTheDocument();
    // The empty list carries the page's one New Loop.
    expect(screen.getAllByRole("button", { name: "New Loop" })).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "New Loop" }));
    expect(await screen.findByRole("dialog", { name: "New Loop" })).toBeInTheDocument();
  });

  it("marks an archived board read only: no next action, no New Loop, Delete in the menu", async () => {
    const user = renderBoard(
      board("board-1", "Platform", { status: "archived" }),
      [REVIEW],
      SUMMARIES,
    );

    expect(await screen.findByText("Archived")).toBeInTheDocument();
    const current = await screen.findByRole("list", { name: "Current Loops" });
    expect(
      await row(current, "Session expiry").findByText("Waits for you to approve the RoadMap"),
    ).toBeInTheDocument();
    expect(within(current).queryByRole("button")).toBeNull();
    // Held with its reason beside it, not silently disabled.
    expect(screen.getByRole("button", { name: "New Loop" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    expect(screen.getByRole("button", { name: "New Loop" })).toHaveAccessibleDescription(
      "The board is read-only",
    );

    await user.click(screen.getByRole("button", { name: "Board actions" }));
    const menu = screen.getByRole("menu", { name: "Board actions" });
    for (const item of [
      "Edit board",
      "Reference material",
      "Board templates",
      "Board history",
      "Restore board",
    ]) {
      expect(within(menu).getByRole("menuitem", { name: item })).toBeInTheDocument();
    }
    expect(within(menu).getByRole("menuitem", { name: "Delete board" })).not.toHaveAttribute(
      "aria-disabled",
    );
    await user.click(within(menu).getByRole("menuitem", { name: "Delete board" }));
    expect(await screen.findByRole("dialog", { name: "Delete board permanently" })).toBeVisible();
  });
});

describe("the global board's page", () => {
  it("offers nothing the server refuses on it: no Loops, no New Loop, its material and history", async () => {
    const user = renderBoard(board("board-1", "Global threads", { is_global: true }), [], []);

    expect(await screen.findByRole("heading", { name: "Global threads", level: 1 })).toBeVisible();
    expect(await screen.findByRole("heading", { name: "Discussions", level: 2 })).toBeVisible();
    expect(screen.queryByRole("heading", { name: /Current Loops/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "New Loop" })).toBeNull();

    await user.click(screen.getByRole("button", { name: "Board actions" }));
    const menu = screen.getByRole("menu", { name: "Board actions" });
    expect(
      within(menu)
        .getAllByRole("menuitem")
        .map((item) => item.textContent),
    ).toEqual(["Reference material", "Board history"]);
  });
});

describe("archiving a board from its page", () => {
  it("offers Undo, which restores it and gives focus back to the board's menu", async () => {
    const shown = { ...PLATFORM };
    const sent: string[] = [];
    const user = renderBoard(shown, [REVIEW], SUMMARIES);
    server.use(
      http.get(apiPath("/boards/board-1"), () => ok(shown)),
      http.post(apiPath("/boards/board-1/:action"), ({ params }) => {
        sent.push(String(params.action));
        shown.status = params.action === "archive" ? "archived" : "active";
        return ok(shown);
      }),
    );
    await user.click(await screen.findByRole("button", { name: "Board actions" }));
    await user.click(screen.getByRole("menuitem", { name: "Archive board" }));
    expect(await screen.findByText("Board archived")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Undo" }));

    expect(await screen.findByText("Board restored")).toBeInTheDocument();
    expect(sent).toEqual(["archive", "restore"]);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Board actions" })).toHaveFocus(),
    );
  });
});
