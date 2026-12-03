import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { DiscussionPage } from "@/features/discussions/DiscussionPage";
import { DiscussionsPage } from "@/features/discussions/DiscussionsPage";
import type { Discussion, DiscussionEvent } from "@/lib/types";
import { ticketCard } from "./msw/cards";
import { inboxHandler } from "./msw/discussionInbox";
import { ended, event, RUN_ID, runHandlers, talkEvents, talking } from "./msw/discussionRuns";
import { discussionHandlers, DISCUSSION_PATH } from "./msw/discussions";
import { apiPath, ok } from "./msw/envelope";
import { GLOBAL_BOARD, GLOBAL_ID, globalThread, globalThreadHandlers } from "./msw/globalThreads";
import { heldAnswers, type HeldAnswers } from "./msw/held";
import { planningDialogHandlers } from "./msw/loops";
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

/** `page` at `url` under `path`, signed in as the member, without waiting for anything. */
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

/** Holds the answer of GET `path` with `data` on `answers`, added after the view's own handlers. */
function holdGet(answers: HeldAnswers, path: string, data: unknown) {
  server.use(
    http.get(apiPath(path), async () => {
      await answers.wait();
      return ok(data);
    }),
  );
}

const EVENTS_PATH = `${DISCUSSION_PATH}/events/history`;

/** The discussion's page over `thread` and its `events`, with one of the two answers held. */
function renderThread(thread: Discussion, events: DiscussionEvent[], held: "thread" | "events") {
  const api = discussionHandlers(thread);
  api.state.events = events;
  server.use(
    ...api.handlers,
    ...runHandlers(api.state),
    ...ticketViewHandlers(ticketCard()).handlers,
    ...planningDialogHandlers().handlers,
  );
  const answers = heldAnswers();
  if (held === "thread") holdGet(answers, DISCUSSION_PATH, thread);
  else holdGet(answers, EVENTS_PATH, { items: events, total: events.length });
  renderAt(DISCUSSION_PATH, "/boards/:boardId/discussions/:discussionId", <DiscussionPage />);
  return answers;
}

function sign() {
  return screen.getByRole("region", { name: "Tralala's suggestion" });
}

const STOPPED = [
  ...talkEvents(),
  event(7, "run_finished", { run_id: RUN_ID, run_status: "stopped" }, MEMBER.name),
];

describe("a discussion's counts and outcome while the thread or its events have not come", () => {
  for (const held of ["events", "thread"] as const) {
    it(`counts the answers only once both have come, the ${held} last`, async () => {
      const answers = renderThread(talking(), talkEvents(), held);

      await waitFor(() => expect(answers.holding()).toBe(1));
      expect(screen.getByText("Loading the discussion…")).toBeInTheDocument();
      expect(screen.queryByText(/agents have answered this round/)).toBeNull();

      answers.release();
      expect(
        await within(
          await screen.findByRole("region", { name: "Tralala's suggestion" }),
        ).findByText("1 of 4 agents have answered this round"),
      ).toBeVisible();
      expect(screen.queryByText("0 of 4 agents have answered this round")).toBeNull();
    });

    it(`names who stopped the run from the start, the ${held} last`, async () => {
      const thread = ended({ status: "stopped", stop_reason: "human_stop" });
      const answers = renderThread(thread, STOPPED, held);

      await waitFor(() => expect(answers.holding()).toBe(1));
      expect(screen.queryByText(/^Stopped/)).toBeNull();

      answers.release();
      const status = await screen.findByRole("group", { name: "Status" });
      expect(status).toHaveTextContent("Stopped by Ada Member");
      expect(sign().nextElementSibling).toHaveTextContent("Stopped by Ada Member");
    });
  }
});

describe("the Discussions page while its lists have not come", () => {
  it("holds the inbox and the global threads in one step each, and Ask globally's place", async () => {
    const global = globalThreadHandlers([]);
    server.use(inboxHandler([]).handler, ...global.handlers);
    const answers = heldAnswers();
    holdGet(answers, "/discussions/inbox", { items: [], total: 0 });
    holdGet(answers, "/boards/global", GLOBAL_BOARD);
    renderAt("/discussions", "/discussions", <DiscussionsPage />);

    await waitFor(() => expect(answers.holding()).toBe(2));
    // One placeholder speaks for the page; the global threads hold their place silently.
    expect(screen.getAllByText(/^Loading/).map((line) => line.textContent)).toEqual([
      "Loading your discussions…",
    ]);
    const region = screen.getByRole("region", { name: "Global threads" });
    const part = within(region);
    expect(region.querySelector("[data-quiet]")).not.toBeNull();
    expect(screen.queryByText("No discussions yet.")).toBeNull();
    expect(screen.queryByRole("button", { name: "Ask globally" })).toBeNull();

    // The board comes first, its threads after it: the list still comes in one step.
    const threads = heldAnswers();
    holdGet(threads, `/boards/${GLOBAL_ID}/discussions`, { items: [], total: 0 });
    answers.release();
    expect(await screen.findByRole("button", { name: "Ask globally" })).toBeInTheDocument();
    await waitFor(() => expect(threads.holding()).toBe(1));
    expect(part.queryByText(/No open global thread/)).toBeNull();
    expect(part.queryByRole("tab", { name: "Open" })).toBeNull();

    threads.release();
    expect(await part.findByText(/No open global thread/)).toBeInTheDocument();
    expect(part.getByRole("tab", { name: "Open" })).toBeInTheDocument();
  });

  it("keeps the open threads, dimmed and inert, until the closed ones have come", async () => {
    const open = globalThread("g-open", "Which licence text goes in the footer");
    const shut = globalThread("g-shut", "Where do the release notes live", { status: "closed" });
    server.use(inboxHandler([]).handler, ...globalThreadHandlers([open, shut]).handlers);
    const user = renderAt("/discussions", "/discussions", <DiscussionsPage />);
    const part = within(await screen.findByRole("region", { name: "Global threads" }));
    await part.findByRole("list", { name: "Open global threads" });

    const answers = heldAnswers();
    server.use(
      http.get(apiPath(`/boards/${GLOBAL_ID}/discussions`), async () => {
        await answers.wait();
        return ok({ items: [shut], total: 1 });
      }),
    );
    await user.click(part.getByRole("tab", { name: "Closed" }));
    await waitFor(() => expect(answers.holding()).toBe(1));
    const kept = part.getByRole("list", { name: "Open global threads" });
    expect(kept.closest("[data-stale]")).toHaveAttribute("inert");

    answers.release();
    const closed = await part.findByRole("list", { name: "Closed global threads" });
    expect(within(closed).getByRole("link", { name: /release notes/ })).toBeInTheDocument();
    expect(closed.closest("[data-stale]")).toBeNull();
  });
});
