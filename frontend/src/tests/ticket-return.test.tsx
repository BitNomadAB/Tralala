import { DndContext } from "@dnd-kit/core";
import { SortableContext } from "@dnd-kit/sortable";
import { render, screen, waitFor, within } from "@testing-library/react";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { CONFLICT_TEXT } from "@/features/cards/useTicketActions";
import { TicketCard } from "@/features/loops/TicketCard";
import type { BoardList, CardDetail, TicketReturn } from "@/lib/types";
import { formatDate } from "@/lib/utils";
import { CARD_PATH, changeCard, ticketCard } from "./msw/cards";
import { apiPath, failure } from "./msw/envelope";
import { NOW } from "./msw/loops";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";
import { column } from "./msw/ticketView";
import { renderTicket, writes } from "./renderTicket";

/** A Loop with a review column between In Progress and Done. */
const WITH_REVIEW: BoardList[] = [
  column("list-1", "Backlog", 0, 3),
  column("list-2", "In Progress", 1, 0),
  column("list-4", "Review", 2, 1, true),
  column("list-3", "Done", 3, 5),
];

/** A Loop whose marked column is named Done, which the server never sends work back from. */
const DONE_MARKED: BoardList[] = [
  column("list-1", "Backlog", 0, 3),
  column("list-3", "Done", 1, 5, true),
];

const REASON = "The tests for the expiry are missing.";
const RETURNED: TicketReturn = { reason: REASON, actor_name: MEMBER.name, created_at: NOW };

const inReview = (extra: Partial<CardDetail> = {}) => ticketCard({ list_id: "list-4", ...extra });

function sendBackButton() {
  return screen.queryByRole("button", { name: "Send back" });
}

/** The server's return: the Ticket goes to the first column with the reason as its open return. */
function returnHandler(view: Awaited<ReturnType<typeof renderTicket>>["view"]) {
  return http.post(apiPath(`${CARD_PATH}/return`), ({ request }) =>
    changeCard(view.state, request, `POST ${CARD_PATH}/return`, (body) => {
      const reason = typeof body.reason === "string" ? body.reason.trim() : "";
      if (!reason) return failure(422, "return_reason_required", "Say why the work is sent back");
      return {
        list_id: "list-1",
        completed_at: null,
        returned: { reason, actor_name: MEMBER.name, created_at: NOW },
      };
    }),
  );
}

describe("sending a Ticket's work back", () => {
  it("offers Send back for a Ticket in the Loop's marked review column", async () => {
    await renderTicket(inReview(), undefined, { lists: WITH_REVIEW });
    expect(sendBackButton()).toBeInTheDocument();
  });

  it.each([
    ["another column", ticketCard({ list_id: "list-2" }), WITH_REVIEW, {}],
    ["the Done column", ticketCard({ list_id: "list-3" }), WITH_REVIEW, {}],
    ["a marked column named Done", ticketCard({ list_id: "list-3" }), DONE_MARKED, {}],
    ["a Loop without a review column", ticketCard({ list_id: "list-2" }), undefined, {}],
    ["a QA task", inReview({ kind: "qa", ticket_key: null }), WITH_REVIEW, {}],
    ["a completed Loop", inReview(), WITH_REVIEW, { stage: "completed" as const }],
  ])("offers no Send back for %s", async (_, card, lists, loop) => {
    await renderTicket(card, undefined, { ...(lists ? { lists } : {}), loop });
    expect(screen.getByRole("button", { name: "Comment" })).toBeInTheDocument();
    expect(sendBackButton()).toBeNull();
  });

  it("will not send without a reason, then sends the reason with the version", async () => {
    const { view, user } = await renderTicket(inReview(), undefined, { lists: WITH_REVIEW });
    server.use(returnHandler(view));
    await user.click(screen.getByRole("button", { name: "Send back" }));
    const dialog = screen.getByRole("dialog", { name: "Send the work back" });
    expect(dialog).toHaveTextContent("from Review back to Backlog");
    const field = within(dialog).getByLabelText("Why is it sent back?");
    expect(field).toHaveFocus();
    await user.type(field, "   ");
    await user.click(within(dialog).getByRole("button", { name: "Send back" }));
    expect(within(dialog).getByText("Say why the work is sent back.")).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(writes(view)).toEqual([]);

    await user.type(field, REASON);
    await user.click(within(dialog).getByRole("button", { name: "Send back" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /Send the work/ })).toBeNull());
    expect(writes(view)).toEqual([
      { route: `POST ${CARD_PATH}/return`, body: { version: 3, reason: REASON } },
    ]);
    // The Ticket is in Backlog now: Send back is gone, and Start work takes the focus.
    const notice = await screen.findByRole("region", { name: "Sent back" });
    expect(notice).toHaveTextContent(REASON);
    expect(sendBackButton()).toBeNull();
    await waitFor(() => expect(screen.getByRole("button", { name: /Start work/ })).toHaveFocus());
  });

  it("shows the server's refusal in the dialog and keeps the reason", async () => {
    const { view, user } = await renderTicket(inReview(), undefined, { lists: WITH_REVIEW });
    server.use(
      http.post(apiPath(`${CARD_PATH}/return`), () =>
        failure(
          409,
          "ticket_not_in_review",
          "Work is sent back only from the review column Review",
        ),
      ),
    );
    await user.click(screen.getByRole("button", { name: "Send back" }));
    const dialog = screen.getByRole("dialog", { name: "Send the work back" });
    await user.type(within(dialog).getByLabelText("Why is it sent back?"), REASON);
    await user.click(within(dialog).getByRole("button", { name: "Send back" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Work is sent back only from the review column Review.",
    );
    expect(within(dialog).getByLabelText("Why is it sent back?")).toHaveValue(REASON);
    expect(writes(view)).toEqual([]);
  });

  it("says to reload when someone changed the Ticket meanwhile", async () => {
    const { view, user } = await renderTicket(inReview(), undefined, { lists: WITH_REVIEW });
    server.use(returnHandler(view));
    view.state.card = { ...view.state.card, version: 4 };
    await user.click(screen.getByRole("button", { name: "Send back" }));
    const dialog = screen.getByRole("dialog", { name: "Send the work back" });
    await user.type(within(dialog).getByLabelText("Why is it sent back?"), REASON);
    await user.click(within(dialog).getByRole("button", { name: "Send back" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(CONFLICT_TEXT);
  });

  it("shows who sent a returned Ticket back and why, at the top of the Ticket", async () => {
    await renderTicket(ticketCard({ returned: RETURNED }), undefined, { lists: WITH_REVIEW });
    const notice = screen.getByRole("region", { name: "Sent back" });
    expect(notice).toHaveTextContent(`Sent back by ${MEMBER.name}`);
    expect(notice).toHaveTextContent(REASON);
  });
});

describe("the returned mark on the Kanban card", () => {
  function renderCard(card: CardDetail) {
    render(
      <DndContext>
        <SortableContext items={[card.id]}>
          <ul>
            <TicketCard card={card} />
          </ul>
        </SortableContext>
      </DndContext>,
    );
  }

  it("marks a card whose work was sent back, with who, when and why on hover", () => {
    renderCard(ticketCard({ returned: RETURNED }));
    const reason = `Sent back by ${MEMBER.name} on ${formatDate(NOW)}: ${REASON}`;
    const mark = screen.getByText("Sent back", { exact: true }).parentElement;
    expect(mark).toHaveAttribute("title", reason);
    expect(mark).toHaveTextContent(`Sent back: ${reason}`);
  });

  it("shows no mark on a card that was not sent back", () => {
    renderCard(ticketCard());
    expect(screen.queryByText("Sent back", { exact: true })).toBeNull();
  });
});
