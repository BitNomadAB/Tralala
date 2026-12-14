import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { DiscussionsPage } from "@/features/discussions/DiscussionsPage";
import type { DiscussionInboxRow } from "@/lib/types";
import { formatDate, formatDateTime } from "@/lib/utils";
import { LocationProbe } from "./LocationProbe";
import { inboxHandler, inboxRow } from "./msw/discussionInbox";
import { globalThreadHandlers } from "./msw/globalThreads";
import { server } from "./msw/server";

const ROUTE = "/boards/board-1/loops/loop-1/tickets/card-1/discussions/wait-1";

function renderInbox(rows: DiscussionInboxRow[], total = rows.length) {
  const api = inboxHandler(rows, total);
  server.use(api.handler, ...globalThreadHandlers([]).handlers);
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/discussions"]}>
          <Routes>
            <Route path="/discussions" element={<DiscussionsPage />} />
            <Route path="*" element={<LocationProbe />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { api, user: userEvent.setup(), queryClient };
}

/** The row (list item) in `list` whose link's name matches `name`. */
function rowWith(list: HTMLElement, name: RegExp): HTMLElement {
  const found = within(list)
    .getAllByRole("listitem")
    .find((item) => within(item).queryByRole("link", { name }) !== null);
  if (!found) throw new Error(`no row with a link named ${String(name)}`);
  return found;
}

const WAITING = inboxRow("wait-1", {
  title: "The assumption for a skipped question",
  question: "Should the agent write the assumption for a skipped question?",
  counts: { go: 2, stop: 1, unclear: 0, missing: 0 },
});
const TALKING = inboxRow("talk-1", {
  title: "Which Loops the Memorial imports first",
  question: "Which Loops should the Memorial import first?",
  status: "discussing",
  run_state: "running",
  waits_for: "agents",
  verdict: null,
  round_count: 1,
  max_rounds: 3,
  board_name: "Memorial",
});
const DECIDED = inboxRow("done-1", {
  title: "Skip the audit entry on a rewrite",
  question: "Can we skip the audit entry when a person rewrites an assumption?",
  status: "vetoed",
  verdict: "no",
  waits_for: "nobody",
  decided_by_name: "Grace Hopper",
  last_activity_at: "2026-11-07T09:00:00Z",
});

describe("the Discussions inbox", () => {
  it("says where a discussion starts and lists the three sections in order with their counts", async () => {
    renderInbox([WAITING, TALKING, DECIDED]);

    expect(screen.getByRole("heading", { name: "Discussions", level: 1 })).toBeVisible();
    expect(
      screen.getByText(
        "Where the agents advise. You decide. A discussion starts from a Ticket with Ask the agents, from a board with New discussion, or here with Ask globally when it belongs to no project. A question on a board can have private threads with the agents, people and keys you choose, listed under the question on its page.",
      ),
    ).toBeVisible();
    await screen.findByRole("list", { name: "Waits for your decision" });
    // Under the page's h1, the sections are h2.
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Waits for your decision 1",
      "Agents are talking 1",
      "Decided 1",
      "Global threads",
    ]);
    const decided = screen.getByRole("list", { name: "Decided" });
    // A row shows the thread's title, never its whole question.
    expect(within(decided).getByRole("link")).toHaveTextContent(DECIDED.title);
    expect(decided).not.toHaveTextContent(DECIDED.question);
    expect(screen.queryByRole("button", { name: /New discussion/ })).toBeNull();
  });

  it("shows a row's mark, title, the text at the right, its id, opener, time, replies and place, and opens the Ticket's discussion", async () => {
    const { user } = renderInbox([WAITING, TALKING, DECIDED]);

    const waitingList = await screen.findByRole("list", { name: "Waits for your decision" });
    const link = within(waitingList).getByRole("link", { name: /The assumption/ });
    expect(link).toHaveAttribute("href", ROUTE);
    expect(link).toHaveTextContent("Yes, with conditions");
    const row = rowWith(waitingList, /The assumption/);
    expect(row).toHaveTextContent(formatDate(WAITING.last_activity_at));
    expect(within(row).getByRole("button", { name: "Copy thread id wait-1" })).toBeVisible();
    expect(row).toHaveTextContent("Opened by Ada Member (person)");
    expect(row).toHaveTextContent(formatDateTime(WAITING.created_at));
    expect(row).toHaveTextContent("3 replies");
    expect(row).toHaveTextContent("SES-1-PH01-001 · Session expiry · Platform");
    // The agents, the sides and the rounds stay in the thread's own view.
    expect(row).not.toHaveTextContent("3 agents");
    expect(row).not.toHaveTextContent("2 for");
    expect(row).not.toHaveTextContent("round 2 of 4");

    const talkingList = screen.getByRole("list", { name: "Agents are talking" });
    expect(within(talkingList).getByRole("link")).toHaveTextContent("Round 2 of 3");
    expect(talkingList).toHaveTextContent("Answering now");

    const decidedList = screen.getByRole("list", { name: "Decided" });
    expect(within(decidedList).getByRole("link")).toHaveTextContent("No");
    expect(decidedList).toHaveTextContent(
      `Vetoed by Grace Hopper · ${formatDate(DECIDED.last_activity_at)}`,
    );

    await user.click(link);
    expect(screen.getByRole("status", { name: "Location" })).toHaveTextContent(ROUTE);
  });

  it("marks a row without agents by its plain answers, and No answer yet while nobody answered", async () => {
    const people = { participant_count: 0, verdict: null, round_count: 0 };
    renderInbox([
      inboxRow("key-1", {
        ...people,
        waits_for: "nobody",
        title: "Who touches the login routes?",
        reply_count: 1,
        last_reply_by: { name: "codex-desktop", type: "user" },
      }),
      inboxRow("none-1", {
        ...people,
        waits_for: "nobody",
        title: "Which week suits the release?",
        reply_count: 0,
        last_reply_by: null,
      }),
    ]);
    const decided = within(await screen.findByRole("list", { name: "Decided" }));
    expect(decided.getByRole("link", { name: /login routes/ })).toHaveTextContent(
      "1 answer from codex-desktop",
    );
    expect(decided.getByRole("link", { name: /release/ })).toHaveTextContent("No answer yet");
  });

  it("marks a row with something new for the person Unread, and opens a board's discussion", async () => {
    const onBoard = inboxRow("board-d", {
      title: "Where should the export live?",
      unread: true,
      loop_id: null,
      loop_key: null,
      loop_name: null,
      card_id: null,
      ticket_key: null,
      card_title: null,
    });
    renderInbox([onBoard, WAITING]);
    const waitingList = await screen.findByRole("list", { name: "Waits for your decision" });
    const waiting = within(waitingList);
    const unread = waiting.getByRole("link", { name: /Where should the export live\?/ });
    expect(unread).toHaveAccessibleName(/^Unread /);
    expect(unread).toHaveAttribute("href", "/boards/board-1/discussions/board-d");
    // A thread on the board belongs to its board alone.
    expect(rowWith(waitingList, /Where should the export live/)).toHaveTextContent(
      "3 replies · Platform",
    );
    const read = waiting.getByRole("link", { name: /The assumption/ });
    expect(read).not.toHaveTextContent("Unread");
  });

  it("says so in a section that has no row", async () => {
    renderInbox([DECIDED]);

    await screen.findByRole("list", { name: "Decided" });
    expect(screen.getByText("Nothing waits for your decision.")).toBeInTheDocument();
    expect(screen.getByText("No agents are talking now.")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Waits for your decision" })).toBeNull();
  });

  it("shows one empty state when nothing is in the inbox", async () => {
    renderInbox([]);

    expect(await screen.findByText("No discussions yet.")).toBeInTheDocument();
    expect(
      screen.getByText(
        "When you ask the agents about a Ticket, start a discussion on a board or ask globally, it shows up here.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /Waits for your decision/ })).toBeNull();
  });

  it("keeps a row in its section while focus is in the lists, and regroups once it leaves", async () => {
    const rows = [WAITING, TALKING];
    const { queryClient } = renderInbox(rows);
    const waiting = await screen.findByRole("list", { name: "Waits for your decision" });
    const link = within(waiting).getByRole("link");
    act(() => link.focus());
    rows[0] = {
      ...WAITING,
      status: "vetoed",
      waits_for: "nobody",
      decided_by_name: "Grace Hopper",
    };
    await act(() => queryClient.invalidateQueries());

    // The row says what it is now, where it was: the link under focus is the same one.
    await waitFor(() =>
      expect(within(waiting).getByRole("listitem")).toHaveTextContent("Vetoed by Grace Hopper"),
    );
    expect(link).toHaveFocus();
    expect(screen.getByText("Nothing decided yet.")).toBeInTheDocument();

    act(() => link.blur());
    const decided = await screen.findByRole("list", { name: "Decided" });
    expect(decided).toHaveTextContent(WAITING.title);
    expect(screen.queryByRole("list", { name: "Waits for your decision" })).toBeNull();
  });

  it("says how many of all the discussions are listed when the inbox is capped", async () => {
    renderInbox([WAITING], 250);

    expect(await screen.findByText("1 of 250 discussions are listed.")).toBeInTheDocument();
  });
});
