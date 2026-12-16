import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { waitingRows } from "@/features/boards/boardSummaries";
import { BulkCloseLoopsDialog } from "@/features/loops/BulkCloseLoopsDialog";
import { isReadyToQuickClose, toCloseableTarget } from "@/features/loops/fasttrackReady";
import { ReadyToVerifyList } from "@/features/loops/ReadyToVerifyList";
import type { Board } from "@/lib/types";
import { board, summary } from "./msw/boards";
import { apiPath, failure, ok } from "./msw/envelope";
import { server } from "./msw/server";

/** A row's board fields as `GET /loops/waiting` gives them. */
function where(entry: Board) {
  return { board_id: entry.id, board_name: entry.name, workflow_mode: entry.workflow_mode };
}

function renderNode(element: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MemoryRouter>{element}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

describe("Quiet POC log on Fasttrack boards", () => {
  it("words a Fasttrack board's row by what is missing alone, a Strict board's by the decisions due", () => {
    const fastBoard = board("b-fast", "Fast project", { workflow_mode: "fasttrack" });
    const strictBoard = board("b-strict", "Strict project", { workflow_mode: "strict" });

    const missingLoop = summary("l-miss", "Needs API key", {
      stage: "in_progress",
      waiting_on: "anyone",
      poc_decisions: { open: 2, built_on_open: 0, missing_open: 1, due: 2, answered: 0 },
    });
    const strictLoop = summary("l-strict", "Strict POC", {
      stage: "in_progress",
      waiting_on: "anyone",
      poc_decisions: { open: 2, built_on_open: 0, missing_open: 0, due: 2, answered: 0 },
    });

    // The server leaves a Fasttrack board's routine decisions out (`review_calls`), so only a Loop
    // that misses something comes from there; its words then name only what is missing.
    const rows = waitingRows({
      items: [
        { ...where(fastBoard), kind: "poc", action: "review_decisions", loop: missingLoop },
        { ...where(strictBoard), kind: "poc", action: "review_decisions", loop: strictLoop },
      ],
      total: 2,
      boards: [],
      unreadable: [],
    });
    const pocRows = rows.filter((row) => row.kind === "poc");
    expect(pocRows.map((row) => row.loop.id)).toEqual(["l-miss", "l-strict"]);
    expect(pocRows[0]?.action.waiting).toBe("1 thing is missing from a person.");
    expect(pocRows[1]?.action.waiting).toBe("2 POC decisions wait for your review.");
  });
});

describe("ReadyToVerifyList and BulkCloseLoopsDialog", () => {
  const fastBoard = board("b-fast", "Fast project", { workflow_mode: "fasttrack" });

  const doneSummary = (id: string, name: string, open = 1, missingOpen = 0) =>
    summary(id, name, {
      stage: "in_progress",
      waiting_on: "person",
      goal: `Deliver ${name}`,
      tickets: {
        ready: 0,
        needs_input: 0,
        blocked: 0,
        not_done: 0,
        completed: 2,
        total: 2,
        needs_person: 0,
        awaiting_confirmation: 0,
        by_column: {},
      },
      poc_decisions: { open, built_on_open: 0, missing_open: missingOpen, due: open, answered: 0 },
    });

  it("closes a ready Fasttrack Loop in one click and creates a fix Ticket when requested", async () => {
    const s1 = doneSummary("loop-1", "Search polish", 2, 1);
    const s2 = doneSummary("loop-2", "Theme toggle", 0, 0);
    expect(isReadyToQuickClose(s1, "fasttrack")).toBe(true);
    expect(isReadyToQuickClose(s1, "strict")).toBe(false);

    const closedPayloads: unknown[] = [];
    const createdCards: unknown[] = [];
    server.use(
      http.post(apiPath("/boards/b-fast/loops/loop-1/completion"), async ({ request }) => {
        closedPayloads.push(await request.json());
        return ok({ id: "hist-1", qa_status: "fasttrack_verified" });
      }),
      http.get(apiPath("/boards/b-fast/loops/loop-2/lists"), () =>
        ok([{ id: "list-1", name: "Backlog", position: 1 }]),
      ),
      http.post(apiPath("/boards/b-fast/loops/loop-2/cards"), async ({ request }) => {
        createdCards.push(await request.json());
        return ok({ id: "card-fix", title: "Fix dark contrast" });
      }),
    );

    renderNode(
      <ReadyToVerifyList
        targets={[toCloseableTarget(fastBoard, s1, 4), toCloseableTarget(fastBoard, s2, 2)]}
        isHuman
      />,
    );

    expect(screen.getByText("1 thing is missing from a person.")).toBeInTheDocument();
    const user = userEvent.setup();

    const [firstClose] = screen.getAllByRole("button", { name: "Looks good -> Close" });
    if (!firstClose) throw new Error("Expected a quick-close button");
    await user.click(firstClose);
    await waitFor(() => expect(closedPayloads).toHaveLength(1));
    expect(closedPayloads[0]).toMatchObject({
      version: 4,
      accepted: true,
      qa_status: "fasttrack_verified",
      accept_open_poc_decisions: true,
    });

    const fixButtons = screen.getAllByRole("button", { name: "Create fix Ticket" });
    const secondFix = fixButtons[1];
    if (!secondFix) throw new Error("Expected a second fix-Ticket button");
    await user.click(secondFix);
    await user.type(screen.getByPlaceholderText("What needs to be fixed?"), "Fix dark contrast");
    await user.click(screen.getByRole("button", { name: "Add fix Ticket" }));
    await waitFor(() =>
      expect(createdCards).toEqual([{ list_id: "list-1", title: "Fix dark contrast" }]),
    );
  });

  it("reports per-Loop successes and 409 failures explicitly during bulk close", async () => {
    const t1 = toCloseableTarget(fastBoard, doneSummary("loop-ok", "First ready", 1, 0), 3);
    const t2 = toCloseableTarget(fastBoard, doneSummary("loop-conflict", "Stale loop", 0, 0), 1);

    server.use(
      http.post(apiPath("/boards/b-fast/loops/loop-ok/completion"), () =>
        ok({ id: "hist-ok", qa_status: "fasttrack_verified" }),
      ),
      http.post(apiPath("/boards/b-fast/loops/loop-conflict/completion"), () =>
        failure(409, "version_conflict", "Loop was modified by another actor"),
      ),
    );

    const onCompleted = vi.fn();
    renderNode(
      <BulkCloseLoopsDialog
        open
        targets={[t1, t2]}
        onClose={() => undefined}
        onCompleted={onCompleted}
      />,
    );

    await userEvent.setup().click(screen.getByRole("button", { name: "Close 2 Loops" }));

    expect(await screen.findByText(/Closed 1 of 2\. 1 could not be closed\./)).toBeInTheDocument();
    expect(screen.getByText("Closed")).toBeInTheDocument();
    expect(screen.getByText(/Loop was modified by another actor/)).toBeInTheDocument();
    expect(onCompleted).toHaveBeenCalledTimes(1);
  });
});
