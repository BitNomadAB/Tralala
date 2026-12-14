import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { useBoardChanges } from "@/app/useBoardChanges";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { TICKET_CHANGED_TEXT } from "@/features/cards/TicketChanged";
import { TicketModal } from "@/features/cards/TicketModal";
import { ticketFingerprint } from "@/features/cards/useTicketChanged";
import { keys } from "@/lib/queries";
import type { ActivityEntry, Comment, TicketFace } from "@/lib/types";
import { CARD_ID, CARD_PATH, ticketCard } from "./msw/cards";
import { apiPath, ok, requestPath } from "./msw/envelope";
import { BOARD_ID, LOOP_ID, NOW } from "./msw/loops";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";
import { ticketViewHandlers } from "./msw/ticketView";

const TITLE = "Rotate the signing key";
const NEW_TITLE = "Rotate the signing key every night";

const FACE: TicketFace = {
  summary: "Old keys stop working after a day.",
  why: "A leaked key works forever today.",
  if_skipped: "A stolen key keeps opening sessions.",
  pros: ["Leaks stop mattering after a day."],
  cons: ["Long jobs sign in again."],
  steps: ["Make a new key every night."],
};

const ENTRY: ActivityEntry = {
  id: "entry-1",
  actor_id: "agent-1",
  actor_type: "agent",
  action: "card.updated",
  entity_type: "card",
  entity_id: CARD_ID,
  request_id: null,
  timestamp: NOW,
  changes: {},
};

const AGENT_COMMENT: Comment = {
  id: "comment-agent",
  card_id: CARD_ID,
  actor_id: "agent-1",
  actor_name: "Builder",
  actor_type: "agent",
  content: "The key now turns over at midnight.",
  created_at: NOW,
  updated_at: NOW,
  after_loop_completed: false,
};

/** Follows the board as the page's header does (`RefreshButton`). */
function FollowBoard() {
  useBoardChanges(BOARD_ID);
  return null;
}

/**
 * The Ticket's dialog over `ticketViewHandlers`, beside what follows the board. The board's
 * activity log has `log.entries` entries (its marker); the card's history is empty. `cardReads`
 * counts every read of the card. `nextMarker` asks for the marker as the five-second poll would.
 */
async function renderDialog(face: TicketFace | null = null) {
  const view = ticketViewHandlers(ticketCard(face ? { summary: face.summary, face } : {}));
  const log = { entries: 3, cardReads: 0 };
  server.use(
    // Answers nothing, so MSW moves on to the next handler: this one only counts the reads.
    http.get(apiPath(CARD_PATH), ({ request }) => {
      if (requestPath(request) === CARD_PATH) log.cardReads += 1;
    }),
    http.get(apiPath(`/boards/${BOARD_ID}/activity`), ({ request }) =>
      new URL(request.url).searchParams.has("entity_id")
        ? ok([])
        : ok([ENTRY], { total: log.entries, limit: 1, offset: 0, has_more: true }),
    ),
    ...view.handlers,
  );
  document.cookie = "tralala_csrf=csrf-changed";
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
          <MemoryRouter>
            <FollowBoard />
            <TicketModal
              boardId={BOARD_ID}
              loopId={LOOP_ID}
              cardId={CARD_ID}
              onClose={() => undefined}
            />
          </MemoryRouter>
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
  await screen.findByRole("heading", { name: TITLE });
  await waitFor(() => {
    expect(queryClient.getQueryData(keys.boardChanges(BOARD_ID))).toBeDefined();
  });
  const nextMarker = async () => {
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: keys.boardChanges(BOARD_ID) });
    });
  };
  return { view, log, nextMarker, user: userEvent.setup() };
}

const status = () => screen.getByText((_, element) => element?.getAttribute("role") === "status");

/** Lets the answer to a look that was just sent arrive. */
async function settle() {
  await act(async () => {
    await new Promise((resolve) => window.setTimeout(resolve, 50));
  });
}

describe("an open Ticket says when it has changed", () => {
  it("shows one line when the Ticket changed elsewhere, and reads it again only on Reload", async () => {
    const { view, log, nextMarker, user } = await renderDialog();
    view.state.card = { ...view.state.card, title: NEW_TITLE, version: 4 };
    log.entries += 1;

    await nextMarker();

    expect(await screen.findByText(TICKET_CHANGED_TEXT)).toBeInTheDocument();
    // The Ticket on screen is still the one that was read.
    expect(screen.getByRole("heading", { name: TITLE })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Reload" }));

    expect(await screen.findByRole("heading", { name: NEW_TITLE })).toBeInTheDocument();
    expect(screen.queryByText(TICKET_CHANGED_TEXT)).toBeNull();
    expect(screen.queryByRole("button", { name: "Reload" })).toBeNull();
    expect(screen.getByRole("heading", { name: NEW_TITLE })).toHaveFocus();
  });

  it("says nothing while the board changes and the Ticket does not", async () => {
    const { log, nextMarker } = await renderDialog();
    const reads = log.cardReads;
    log.entries += 1;

    await nextMarker();
    await waitFor(() => expect(log.cardReads).toBe(reads + 1));
    await settle();

    expect(screen.queryByText(TICKET_CHANGED_TEXT)).toBeNull();
    expect(status()).toBeEmptyDOMElement();
  });

  it("does not count the person's own change", async () => {
    const { log, nextMarker, user } = await renderDialog();
    await user.type(screen.getByRole("textbox", { name: "New comment" }), "Looks right");
    await user.click(screen.getByRole("button", { name: "Send comment" }));
    expect(await screen.findByText("Looks right")).toBeInTheDocument();
    const reads = log.cardReads;
    log.entries += 1;

    await nextMarker();
    await waitFor(() => expect(log.cardReads).toBeGreaterThan(reads));
    await settle();

    expect(screen.queryByText(TICKET_CHANGED_TEXT)).toBeNull();
  });

  it("keeps the person's unsaved text when they reload", async () => {
    const { view, log, nextMarker, user } = await renderDialog(FACE);
    await user.click(screen.getByRole("button", { name: "Edit what will be done" }));
    const form = screen.getByRole("form", { name: "Edit the face" });
    await user.type(within(form).getByLabelText("Summary"), " Mine.");
    await user.type(screen.getByRole("textbox", { name: "New comment" }), "Half a thought");
    view.state.card = {
      ...view.state.card,
      comments: [AGENT_COMMENT],
      comment_count: 1,
    };
    log.entries += 1;

    await nextMarker();
    await user.click(await screen.findByRole("button", { name: "Reload" }));

    expect(await screen.findByText(AGENT_COMMENT.content)).toBeInTheDocument();
    expect(screen.queryByText(TICKET_CHANGED_TEXT)).toBeNull();
    expect(
      within(screen.getByRole("form", { name: "Edit the face" })).getByLabelText("Summary"),
    ).toHaveValue(`${FACE.summary} Mine.`);
    expect(screen.getByRole("textbox", { name: "New comment" })).toHaveValue("Half a thought");
  });
});

describe("ticketFingerprint", () => {
  const card = ticketCard();

  it("changes with the card's version, its comments and its checklists", () => {
    const base = ticketFingerprint(card);
    expect(ticketFingerprint({ ...card, version: 4 })).not.toBe(base);
    expect(ticketFingerprint({ ...card, comments: [AGENT_COMMENT] })).not.toBe(base);
    expect(
      ticketFingerprint({
        ...card,
        checklists: [
          {
            id: "checklist-1",
            card_id: CARD_ID,
            title: "Steps",
            position: 0,
            items: [
              {
                id: "item-1",
                checklist_id: "checklist-1",
                text: "A",
                completed: true,
                position: 0,
              },
            ],
          },
        ],
      }),
    ).not.toBe(base);
  });

  it("changes with what other Tickets decide for it, and not with a read of the same card", () => {
    expect(ticketFingerprint({ ...card, awaiting_confirmation: true })).not.toBe(
      ticketFingerprint(card),
    );
    expect(ticketFingerprint({ ...card })).toBe(ticketFingerprint(card));
  });
});
