import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { TicketModal } from "@/features/cards/TicketModal";
import { keys } from "@/lib/queries";
import { CARD_ID, ticketCard } from "./msw/cards";
import { BOARD_ID, LOOP_ID } from "./msw/loops";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";
import { ticketViewHandlers } from "./msw/ticketView";

const TASK = "Sign the contract";
const OTHER_ID = "card-2";

/**
 * A person's task open over the Kanban, with the view of another Ticket of the Loop read before
 * and closed since: what that Ticket waits for is the task's confirmation.
 */
async function renderTask() {
  const view = ticketViewHandlers(
    ticketCard({ title: TASK, required_actor: "human", human_action_required: true }),
  );
  server.use(...view.handlers);
  document.cookie = "tralala_csrf=csrf-decision";
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  queryClient.setQueryData(
    keys.card(BOARD_ID, LOOP_ID, OTHER_ID),
    ticketCard({ id: OTHER_ID, title: "Send the mail", awaiting_confirmation: true }),
  );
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
  await screen.findByRole("heading", { name: TASK });
  return { queryClient, user: userEvent.setup() };
}

describe("a decision on a Ticket", () => {
  it("has every other Ticket view of the Loop read again when it is opened next", async () => {
    const { queryClient, user } = await renderTask();
    const other = () => queryClient.getQueryState(keys.card(BOARD_ID, LOOP_ID, OTHER_ID));
    expect(other()?.isInvalidated).toBe(false);

    await user.click(screen.getByRole("button", { name: "Confirm human action" }));

    await waitFor(() => expect(other()?.isInvalidated).toBe(true));
  });
});
