import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { http } from "msw";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { TicketPage } from "@/features/cards/TicketPage";
import { DiscussionPage } from "@/features/discussions/DiscussionPage";
import { CARD_PATH, ticketCard } from "./msw/cards";
import { runHandlers } from "./msw/discussionRuns";
import {
  discussion,
  discussionHandlers,
  DISCUSSION_PATH,
  QUESTION,
  TICKET_KEY,
} from "./msw/discussions";
import { apiPath, ok } from "./msw/envelope";
import { heldAnswers } from "./msw/held";
import { LOOP, LOOP_PATH, planningDialogHandlers } from "./msw/loops";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";
import { PHASE_NAME, READINESS, ticketViewHandlers } from "./msw/ticketView";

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

/** Holds the answer of GET `path` with `data` until the test releases it. */
function holdGet(path: string, data: unknown) {
  const answers = heldAnswers();
  server.use(
    http.get(apiPath(path), async () => {
      await answers.wait();
      return ok(data);
    }),
  );
  return answers;
}

/** The names the breadcrumb shows, in their order. */
function crumbNames(): string[] {
  const trail = screen.getByRole("navigation", { name: "Breadcrumb" });
  // Every crumb is a child of the trail; the slashes between them are hidden, a placeholder busy.
  return [...trail.children]
    .filter((crumb) => !crumb.hasAttribute("aria-hidden") && !crumb.hasAttribute("aria-busy"))
    .map((crumb) => crumb.textContent);
}

const TICKET_ROUTE = "/boards/:boardId/loops/:loopId/tickets/:cardId";
const TICKET_URL = CARD_PATH.replace("/cards/", "/tickets/");

describe("the Ticket's page while it loads", () => {
  it("holds the breadcrumb's place and the Ticket's, with the way back standing", async () => {
    const card = ticketCard();
    server.use(...ticketViewHandlers(card).handlers);
    const answers = holdGet(CARD_PATH, card);
    const { container } = renderAt(TICKET_URL, TICKET_ROUTE, <TicketPage />);

    await waitFor(() => expect(answers.holding()).toBe(1));
    expect(screen.getByText("Loading the Ticket…")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the board" })).toBeInTheDocument();
    expect(crumbNames()).toEqual([]);
    expect(container.querySelector('[data-shape="crumbs"]')).not.toBeNull();

    answers.release();
    expect(await screen.findByRole("heading", { level: 1, name: card.title })).toBeInTheDocument();
    expect(crumbNames()).toEqual([
      "Platform",
      `${LOOP.key} ${LOOP.name}`,
      `Phase 1 · ${PHASE_NAME}`,
      card.ticket_key,
    ]);
  });

  it("keeps the names and the Ticket back until the plan has named the Phase, so they come in one step", async () => {
    const card = ticketCard();
    server.use(...ticketViewHandlers(card).handlers);
    const answers = holdGet(`${LOOP_PATH}/readiness`, READINESS);
    const { container } = renderAt(TICKET_URL, TICKET_ROUTE, <TicketPage />);

    await waitFor(() => expect(answers.holding()).toBeGreaterThan(0));
    // The plan names the Phase in the head and what the Ticket depends on in its Details too.
    expect(screen.getByText("Loading the Ticket…")).toBeInTheDocument();
    expect(crumbNames()).toEqual([]);
    expect(container.querySelector('[data-shape="crumbs"]')).not.toBeNull();

    answers.release();
    expect(await screen.findByRole("heading", { level: 1, name: card.title })).toBeInTheDocument();
    await waitFor(() => expect(crumbNames()).toHaveLength(4));
    expect(crumbNames()[2]).toBe(`Phase 1 · ${PHASE_NAME}`);
    expect(container.querySelector('[data-shape="crumbs"]')).toBeNull();
  });
});

describe("a discussion's page while it loads", () => {
  it("holds the breadcrumb's place until the thread says where it belongs, then names it all", async () => {
    const thread = discussion();
    const api = discussionHandlers(thread);
    server.use(
      ...api.handlers,
      ...runHandlers(api.state),
      ...ticketViewHandlers(ticketCard()).handlers,
      ...planningDialogHandlers().handlers,
    );
    const answers = holdGet(DISCUSSION_PATH, thread);
    renderAt(DISCUSSION_PATH, "/boards/:boardId/discussions/:discussionId", <DiscussionPage />);

    await waitFor(() => expect(answers.holding()).toBe(1));
    expect(screen.getByText("Loading the discussion…")).toBeInTheDocument();
    expect(crumbNames()).toEqual([]);

    answers.release();
    expect(await screen.findByRole("heading", { level: 1, name: QUESTION })).toBeInTheDocument();
    await waitFor(() => expect(crumbNames()).toHaveLength(4));
    const trail = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(trail).getByRole("link", { name: TICKET_KEY })).toBeInTheDocument();
    expect(crumbNames()[0]).toBe("Platform");
  });
});
