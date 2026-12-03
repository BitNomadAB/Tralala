import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import type { ReactNode } from "react";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { TicketModal } from "@/features/cards/TicketModal";
import { TicketPage } from "@/features/cards/TicketPage";
import type { CardDetail, TicketFace } from "@/lib/types";
import { CARD_ID, ticketCard } from "./msw/cards";
import { apiPath, ok } from "./msw/envelope";
import { BOARD_ID, LOOP_ID, LOOP_PATH } from "./msw/loops";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";
import { ticketViewHandlers } from "./msw/ticketView";

const FIRST_FACE: TicketFace = {
  summary: "Old keys stop working after a day.",
  why: "A leaked key works forever today.",
  if_skipped: "A stolen key keeps opening sessions.",
  pros: ["Leaks stop mattering after a day."],
  cons: ["Long jobs sign in again."],
  steps: ["Make a new key every night."],
};

const OTHER_ID = "card-2";
const OTHER_PATH = `${LOOP_PATH}/cards/${OTHER_ID}`;
const OTHER_TITLE = "Expire idle sessions";
const OTHER_FACE: TicketFace = {
  summary: "An idle session ends after an hour.",
  why: "A forgotten tab stays signed in today.",
  if_skipped: "A shared computer keeps someone signed in.",
  pros: ["Less to lose from a forgotten tab."],
  cons: ["People sign in more often."],
  steps: ["End a session after an hour without a request."],
};
// Short on purpose: every key typed draws the whole Ticket again, and the test is about where a
// draft goes, not about how long it is.
const DRAFT = " First.";
const COMMENT = "For one";

/**
 * The first Ticket over `ticketViewHandlers` and a second one, its read, its notes and mentions,
 * and its face's `PATCH`, which records the body and answers the card with a new version.
 */
function twoTickets() {
  const first = ticketViewHandlers(ticketCard({ summary: FIRST_FACE.summary, face: FIRST_FACE }));
  let other: CardDetail = ticketCard({
    id: OTHER_ID,
    title: OTHER_TITLE,
    ticket_key: "SES-1-PH01-002",
    plan_item_id: null,
    summary: OTHER_FACE.summary,
    face: OTHER_FACE,
    version: 7,
  });
  const otherWrites: { route: string; body: unknown }[] = [];
  server.use(
    ...first.handlers,
    http.get(apiPath(OTHER_PATH), () => ok(other)),
    http.get(apiPath(`${OTHER_PATH}/mentions`), () => ok([])),
    http.get(apiPath(`${OTHER_PATH}/notes`), () => ok([])),
    http.patch(apiPath(OTHER_PATH), async ({ request }) => {
      const body: unknown = await request.json();
      otherWrites.push({ route: `PATCH ${OTHER_PATH}`, body });
      other = { ...other, version: other.version + 1 };
      const { checklists, comments, ...card } = other;
      return ok(card);
    }),
    http.post(apiPath(`${OTHER_PATH}/comments`), async ({ request }) => {
      otherWrites.push({ route: `POST ${OTHER_PATH}/comments`, body: await request.json() });
      return ok({});
    }),
  );
  document.cookie = "tralala_csrf=csrf-drafts";
  return { firstWrites: first.state.bodies, otherWrites };
}

function Providers({ children }: { children: ReactNode }) {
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
  return (
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={auth}>
        <ToastProvider>{children}</ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>
  );
}

/** Opens the first Ticket's face for editing and writes a comment, neither of them sent. */
async function writeDrafts(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("button", { name: "Edit what will be done" }));
  const form = screen.getByRole("form", { name: "Edit the face" });
  await user.type(within(form).getByLabelText("Summary"), DRAFT);
  await user.type(screen.getByRole("textbox", { name: "New comment" }), COMMENT);
}

/** The second Ticket shows nothing of the drafts, and its face saves its own text only. */
async function expectNoDraftFollowed(
  user: ReturnType<typeof userEvent.setup>,
  writes: ReturnType<typeof twoTickets>,
) {
  await screen.findByRole("heading", { name: OTHER_TITLE });
  expect(screen.queryByRole("form", { name: "Edit the face" })).toBeNull();
  expect(screen.getByRole("textbox", { name: "New comment" })).toHaveValue("");
  expect(screen.getByRole("button", { name: "Send comment" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Edit what will be done" }));
  const form = screen.getByRole("form", { name: "Edit the face" });
  expect(within(form).getByLabelText("Summary")).toHaveValue(OTHER_FACE.summary);
  await user.click(within(form).getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.queryByRole("form", { name: "Edit the face" })).toBeNull());
  expect(writes.otherWrites).toEqual([
    { route: `PATCH ${OTHER_PATH}`, body: { version: 7, ...OTHER_FACE } },
  ]);
  expect(writes.firstWrites).toEqual([]);
}

describe("a draft does not follow to another Ticket", () => {
  it("in the dialog over the Kanban, when the dialog shows another Ticket", async () => {
    const writes = twoTickets();
    const user = userEvent.setup();
    const modal = (cardId: string) => (
      <Providers>
        <MemoryRouter>
          <TicketModal
            boardId={BOARD_ID}
            loopId={LOOP_ID}
            cardId={cardId}
            onClose={() => undefined}
          />
        </MemoryRouter>
      </Providers>
    );
    // The second Ticket was seen first, so it is cached and shows at once when it comes back.
    const { rerender } = render(modal(OTHER_ID));
    await screen.findByRole("heading", { name: OTHER_TITLE });
    rerender(modal(CARD_ID));
    await screen.findByRole("heading", { name: "Rotate the signing key" });
    await writeDrafts(user);
    rerender(modal(OTHER_ID));
    await expectNoDraftFollowed(user, writes);
    // Back on the first Ticket its drafts are gone too: nothing waits to be sent anywhere.
    rerender(modal(CARD_ID));
    await screen.findByRole("heading", { name: "Rotate the signing key" });
    expect(screen.getByRole("textbox", { name: "New comment" })).toHaveValue("");
  });

  it("on the Ticket's page, when a link opens another Ticket's page", async () => {
    const writes = twoTickets();
    const user = userEvent.setup();
    const page = (cardId: string) => `/boards/${BOARD_ID}/loops/${LOOP_ID}/tickets/${cardId}`;
    render(
      <Providers>
        <MemoryRouter initialEntries={[page(OTHER_ID)]}>
          <nav aria-label="Elsewhere">
            <Link to={page(CARD_ID)}>The first Ticket</Link>
            <Link to={page(OTHER_ID)}>The second Ticket</Link>
          </nav>
          <Routes>
            <Route path="/boards/:boardId/loops/:loopId/tickets/:cardId" element={<TicketPage />} />
          </Routes>
        </MemoryRouter>
      </Providers>,
    );
    await screen.findByRole("heading", { name: OTHER_TITLE });
    await user.click(screen.getByRole("link", { name: "The first Ticket" }));
    await screen.findByRole("heading", { name: "Rotate the signing key" });
    await writeDrafts(user);
    await user.click(screen.getByRole("link", { name: "The second Ticket" }));
    await expectNoDraftFollowed(user, writes);
  });
});
