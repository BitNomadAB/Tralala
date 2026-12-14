import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { BoardDiscussions } from "@/features/discussions/BoardDiscussions";
import { DiscussionsPage } from "@/features/discussions/DiscussionsPage";
import type { Discussion } from "@/lib/types";
import { boardDiscussionHandlers, boardThread } from "./msw/boardDiscussions";
import { inboxHandler } from "./msw/discussionInbox";
import { apiPath, ok } from "./msw/envelope";
import { GLOBAL_ID, globalThread, globalThreadHandlers } from "./msw/globalThreads";
import { heldAnswers } from "./msw/held";
import { server } from "./msw/server";

const QUESTION = "Who owns the payment API";

/** A global question two roles take part in, before either answered and with no round yet. */
function asked(extra: Partial<Discussion> = {}): Discussion {
  return globalThread("g-asked", QUESTION, {
    participant_count: 2,
    reply_count: 0,
    last_reply_by: null,
    message_count: 1,
    synthesis: null,
    unread: false,
    run_state: "idle",
    ...extra,
  });
}

/** The same question once both roles answered, new for the reader. */
const ANSWERED = asked({
  reply_count: 2,
  last_reply_by: { name: "Coordinator", type: "agent" },
  message_count: 3,
  unread: true,
});

function renderWith(children: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MemoryRouter>{children}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

async function later(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

async function row(text: string) {
  const link = (await screen.findByText(text)).closest("a");
  if (link === null) throw new Error(`no row for ${text}`);
  return link;
}

describe("the lists of threads follow the server", () => {
  beforeEach(() => {
    // Fake time that also moves on its own, so the page can load; the tests then jump ahead.
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows under Global threads that the roles answered, at the next read 30 s later", async () => {
    const api = globalThreadHandlers([asked()]);
    server.use(inboxHandler([]).handler, ...api.handlers);
    renderWith(<DiscussionsPage />);
    const before = await row(QUESTION);
    expect(before).toHaveTextContent("No answer yet");
    expect(before).not.toHaveTextContent("Unread");
    const reads = api.state.queries.length;

    api.state.threads = [ANSWERED];
    await later(2_000);
    expect(api.state.queries).toHaveLength(reads);
    await later(30_000);

    await waitFor(() =>
      expect(screen.getByText(QUESTION).closest("a")).toHaveTextContent(
        "2 answers, latest from Coordinator",
      ),
    );
    const after = screen.getByText(QUESTION).closest("a");
    expect(after).toHaveTextContent("Unread");
    expect(screen.getByText(QUESTION).closest("li")).toHaveTextContent("2 replies");
  });

  it("reads again every 1.5 s while a thread on screen has a round running", async () => {
    const api = globalThreadHandlers([asked({ run_state: "running" })]);
    server.use(inboxHandler([]).handler, ...api.handlers);
    renderWith(<DiscussionsPage />);
    expect(await row(QUESTION)).toHaveTextContent("Agents are answering");
    const reads = api.state.queries.length;

    api.state.threads = [ANSWERED];
    await later(1_600);

    expect(api.state.queries.length).toBeGreaterThan(reads);
    await waitFor(() =>
      expect(screen.getByText(QUESTION).closest("a")).toHaveTextContent(
        "2 answers, latest from Coordinator",
      ),
    );
    // Once no round runs, the list goes back to its 30 s.
    const settled = api.state.queries.length;
    await later(3_000);
    expect(api.state.queries).toHaveLength(settled);
  });

  it("reads a board's own list again 30 s later too", async () => {
    const list = boardDiscussionHandlers([boardThread({ ...asked(), id: "b-1" })]);
    server.use(...list.handlers);
    renderWith(<BoardDiscussions boardId="board-1" readOnly={false} />);
    expect(await row(QUESTION)).toHaveTextContent("No answer yet");

    list.state.threads = [boardThread({ ...ANSWERED, id: "b-1" })];
    await later(30_000);

    await waitFor(() =>
      expect(screen.getByText(QUESTION).closest("a")).toHaveTextContent("Unread"),
    );
  });
});

describe("the heading of Global threads", () => {
  it("counts the threads under the filter, and keeps the count while the other filter loads", async () => {
    const open = [asked({ id: "g-1" }), asked({ id: "g-2", title: "Where the docs live" })];
    const shut = globalThread("g-3", "Old question", { status: "closed" });
    const answers = heldAnswers();
    const held = { on: false };
    server.use(inboxHandler([]).handler, ...globalThreadHandlers(open).handlers);
    renderWith(<DiscussionsPage />);
    const user = userEvent.setup();
    // Before the list has come the heading has no count.
    expect(await screen.findByRole("region", { name: "Global threads" })).toBeInTheDocument();
    const region = await screen.findByRole("region", { name: "Global threads 2" });

    server.use(
      http.get(apiPath(`/boards/${GLOBAL_ID}/discussions`), async () => {
        held.on = true;
        await answers.wait();
        return ok({ items: [shut], total: 1 });
      }),
    );
    await user.click(within(region).getByRole("tab", { name: "Closed" }));
    await waitFor(() => expect(answers.holding()).toBe(1));
    expect(screen.getByRole("region", { name: "Global threads 2" })).toBe(region);

    answers.release();
    expect(await screen.findByRole("region", { name: "Global threads 1" })).toBe(region);
    expect(within(region).getByRole("list", { name: "Closed global threads" })).toBeVisible();
    expect(held.on).toBe(true);
  });
});
