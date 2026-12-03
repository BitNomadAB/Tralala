import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { TicketPage } from "@/features/cards/TicketPage";
import type { TicketFace } from "@/lib/types";
import { attachment, ATTACHMENTS_PATH } from "./msw/attachments";
import { CARD_PATH, ticketCard } from "./msw/cards";
import { apiPath, ok } from "./msw/envelope";
import { heldAnswers, type HeldAnswers } from "./msw/held";
import { BOARD_ID, LOOP, LOOP_PATH } from "./msw/loops";
import { cardNote, NOTES_PATH } from "./msw/notes";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";
import { COLUMNS, ticketViewHandlers } from "./msw/ticketView";

const AUTH = {
  actor: MEMBER,
  loading: false,
  login: () => Promise.resolve(MEMBER),
  logout: () => Promise.resolve(),
  refresh: () => Promise.resolve(MEMBER),
  addressForgotten: false,
  signOutLocally: () => undefined,
};

const TICKET_URL = CARD_PATH.replace("/cards/", "/tickets/");

const FACE: TicketFace = {
  summary: "Rotate the key",
  why: "The old key leaked.",
  if_skipped: "",
  pros: [],
  cons: [],
  steps: ["Make a new key"],
};

/** The Ticket's page, signed in as the member, without waiting for anything. */
function renderPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={AUTH}>
        <ToastProvider>
          <MemoryRouter initialEntries={[TICKET_URL]}>
            <Routes>
              <Route
                path="/boards/:boardId/loops/:loopId/tickets/:cardId"
                element={<TicketPage />}
              />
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

describe("the Ticket while what it decides on has not come", () => {
  it("offers Start work once the columns have come, and never Mark complete before it", async () => {
    server.use(...ticketViewHandlers(ticketCard()).handlers);
    const answers = heldAnswers();
    holdGet(answers, `${LOOP_PATH}/lists`, COLUMNS);
    renderPage();

    await waitFor(() => expect(answers.holding()).toBe(1));
    expect(screen.getByText("Loading the Ticket…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Mark complete/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Start work/ })).toBeNull();

    answers.release();
    expect(await screen.findByRole("button", { name: /Start work/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Mark complete/ })).toBeNull();
  });

  it("never draws editing, archiving, the notes' composer or the upload on a completed Loop", async () => {
    const completed = { stage: "completed" as const };
    server.use(...ticketViewHandlers(ticketCard(), { loop: completed }).handlers);
    const answers = heldAnswers();
    holdGet(answers, LOOP_PATH, { ...LOOP, ...completed });
    const user = renderPage();

    await waitFor(() => expect(answers.holding()).toBe(1));
    const writable = () => [
      screen.queryByRole("button", { name: "Add file" }),
      screen.queryByRole("button", { name: "Edit what will be done" }),
      screen.queryByRole("button", { name: "Ask the agents" }),
      screen.queryByRole("textbox", { name: "Add a note" }),
      screen.queryByText("Drop a file here, or use Add file."),
    ];
    expect(writable().every((element) => element === null)).toBe(true);

    answers.release();
    await screen.findByRole("heading", { level: 1, name: "Rotate the signing key" });
    expect(writable().every((element) => element === null)).toBe(true);
    await user.click(screen.getByRole("button", { name: "More actions" }));
    const more = screen.getByRole("list", { name: "More actions" });
    expect(within(more).queryByRole("button", { name: "Archive" })).toBeNull();
  });
});

describe("the Ticket's parts that come after it", () => {
  it("hold their places, show no 0 or empty line first, and Your notes does not open by itself", async () => {
    server.use(...ticketViewHandlers(ticketCard({ face: FACE }), { notes: [cardNote()] }).handlers);
    const answers = heldAnswers();
    holdGet(answers, NOTES_PATH, [cardNote()]);
    holdGet(answers, ATTACHMENTS_PATH, [attachment()]);
    holdGet(answers, `/boards/${BOARD_ID}/activity`, []);
    renderPage();

    await screen.findByRole("heading", { level: 1, name: "Rotate the signing key" });
    await waitFor(() => expect(answers.holding()).toBe(3));
    expect(screen.getByRole("heading", { name: "Files" })).toBeInTheDocument();
    expect(screen.queryByText("No files yet")).toBeNull();
    expect(screen.queryByText("No history yet.")).toBeNull();
    expect(screen.queryByText("1 note")).toBeNull();
    // Silent: the Ticket's placeholder spoke, and the History tab is not on screen.
    expect(screen.queryByText(/^Loading/)).toBeNull();
    expect(document.querySelectorAll('[data-slot="placeholder"][data-quiet]').length).toBe(3);

    answers.release();
    expect(await screen.findByRole("heading", { name: "Files 1" })).toBeInTheDocument();
    expect(await screen.findByText("1 note")).toBeInTheDocument();
    expect(screen.getByText("Your notes").closest("details")?.open).toBe(false);
  });

  it("says the discussions load when their tab is chosen, and says none only once the list has come", async () => {
    server.use(...ticketViewHandlers(ticketCard()).handlers);
    const answers = heldAnswers();
    holdGet(answers, `/boards/${BOARD_ID}/discussions`, { items: [], total: 0 });
    const user = renderPage();

    await screen.findByRole("heading", { level: 1, name: "Rotate the signing key" });
    await waitFor(() => expect(answers.holding()).toBe(1));
    await user.click(screen.getByRole("tab", { name: "Discussions" }));
    expect(screen.getByText("Loading the discussions…")).toBeInTheDocument();
    expect(screen.queryByText(/No discussion/i)).toBeNull();

    answers.release();
    expect(await screen.findByRole("tab", { name: "Discussions 0" })).toBeInTheDocument();
    expect(screen.queryByText("Loading the discussions…")).toBeNull();
  });
});
