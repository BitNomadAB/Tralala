import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { DiscussionPage } from "@/features/discussions/DiscussionPage";
import { BOARD_TITLE, boardThread } from "./msw/boardDiscussions";
import { discussionHandlers, DISCUSSION_ID } from "./msw/discussions";
import { apiPath, ok } from "./msw/envelope";
import { BOARD_ID } from "./msw/loops";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";
import { ticketViewHandlers } from "./msw/ticketView";

const OTHER_ID = "discussion-2";
const OTHER_PATH = `/boards/${BOARD_ID}/discussions/${OTHER_ID}`;
const OTHER_TITLE = "Where the backups live";
const page = (id: string) => `/boards/${BOARD_ID}/discussions/${id}`;

/**
 * Two threads on the board: the fixture's, answered by `discussionHandlers`, and a second one,
 * its read, its events and its replies, each recorded in `otherWrites`.
 */
function twoThreads() {
  const first = discussionHandlers(boardThread());
  const other = boardThread({ id: OTHER_ID, title: OTHER_TITLE, goal: "Which disk?" });
  const otherWrites: { route: string; body: unknown }[] = [];
  const view = ticketViewHandlers();
  server.use(
    ...first.handlers,
    http.get(apiPath(OTHER_PATH), () => ok(other)),
    http.get(apiPath(`${OTHER_PATH}/events/history`), () => ok({ items: [], total: 0 })),
    http.post(apiPath(`${OTHER_PATH}/read`), () =>
      ok({ discussion_id: OTHER_ID, actor_id: MEMBER.id, last_read_at: other.updated_at }),
    ),
    http.post(apiPath(`${OTHER_PATH}/messages`), async ({ request }) => {
      otherWrites.push({ route: "messages", body: await request.json() });
      return ok({ ...other, auto_run: "started" });
    }),
    ...view.handlers,
  );
  document.cookie = "tralala_csrf=csrf-drafts";
  return { firstWrites: first.state.bodies, otherWrites };
}

function renderThreads() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const auth = {
    actor: MEMBER,
    loading: false,
    login: () => Promise.resolve(MEMBER),
    logout: () => Promise.resolve(),
    refresh: () => Promise.resolve(MEMBER),
    addressForgotten: false,
    signOutLocally: () => undefined,
  };
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={auth}>
        <ToastProvider>
          <MemoryRouter initialEntries={[page(OTHER_ID)]}>
            <nav aria-label="Elsewhere">
              <Link to={page(DISCUSSION_ID)}>The first thread</Link>
              <Link to={page(OTHER_ID)}>The second thread</Link>
            </nav>
            <Routes>
              <Route
                path="/boards/:boardId/discussions/:discussionId"
                element={<DiscussionPage />}
              />
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("a reply does not follow to another discussion", () => {
  it("on the discussion's page, when a link opens another thread", async () => {
    const writes = twoThreads();
    const user = userEvent.setup();
    renderThreads();
    // The second thread was seen first, so it is cached and shows at once when it comes back.
    await screen.findByRole("heading", { level: 1, name: OTHER_TITLE });
    await user.click(screen.getByRole("link", { name: "The first thread" }));
    await screen.findByRole("heading", { level: 1, name: BOARD_TITLE });
    // Short replies: every key typed draws the thread again, and the test is about where they go.
    await user.type(screen.getByRole("textbox", { name: "Reply" }), "For one");
    await user.type(screen.getByRole("textbox", { name: "About Ticket" }), "SES-1-PH01-001");

    await user.click(screen.getByRole("link", { name: "The second thread" }));
    await screen.findByRole("heading", { level: 1, name: OTHER_TITLE });
    expect(screen.getByRole("textbox", { name: "Reply" })).toHaveValue("");
    expect(screen.getByRole("textbox", { name: "About Ticket" })).toHaveValue("");
    // Sending now says the reply is empty instead of sending the first thread's text here.
    await user.click(screen.getByRole("button", { name: "Ask again" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Reply" })).toHaveFocus());
    expect(writes.otherWrites).toEqual([]);
    expect(writes.firstWrites).toEqual([]);

    await user.type(screen.getByRole("textbox", { name: "Reply" }), "For two");
    await user.click(screen.getByRole("button", { name: "Ask again" }));
    await waitFor(() =>
      expect(writes.otherWrites).toEqual([{ route: "messages", body: { content: "For two" } }]),
    );
  });
});
