import { act, screen, waitFor, within } from "@testing-library/react";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { keys } from "@/lib/queries";
import { ticketCard } from "./msw/cards";
import { apiPath, ok } from "./msw/envelope";
import { kanbanHandlers, type KanbanServer } from "./msw/kanban";
import { BOARD_ID, LOOP_ID, LOOP_PATH } from "./msw/loops";
import { COLUMNS } from "./msw/ticketView";
import { renderLoopPage } from "./renderLoopPage";

/** The titles of a column's cards, top to bottom. */
function titles(column: HTMLElement): (string | null)[] {
  return within(column)
    .queryAllByRole("button")
    .filter((button) => button.hasAttribute("data-ticket-open"))
    .map((button) => button.textContent);
}

/**
 * Backlog holds two Tickets; In Progress and Done are empty. While `holdReads` is set, each read of
 * a column's cards is held until the test answers it, and is then answered with what the column
 * held when the read arrived; `reads` are those answers. A card's move is held until `answerMove`.
 */
function heldBoard() {
  const kanban: KanbanServer = {
    lists: [...COLUMNS],
    cards: [
      ticketCard({ id: "card-1", title: "Rotate the signing key" }),
      ticketCard({ id: "card-2", title: "Expire idle sessions", ticket_key: "SES-1-PH01-002" }),
    ],
    writes: [],
  };
  const state: {
    holdReads: boolean;
    reads: (() => void)[];
    answered: number;
    answerMove: () => void;
  } = { holdReads: false, reads: [], answered: 0, answerMove: () => undefined };
  const handlers = [
    http.get(apiPath(`${LOOP_PATH}/cards`), async ({ request }) => {
      if (!state.holdReads) return undefined;
      const listId = new URL(request.url).searchParams.get("list_id") ?? "";
      const held = kanban.cards.filter((card) => card.list_id === listId);
      await new Promise<void>((resolve) => {
        state.reads.push(resolve);
      });
      state.answered += 1;
      return ok(held);
    }),
    // Answers nothing once let through, so the Kanban's own move below takes it.
    http.post(apiPath(`${LOOP_PATH}/cards/:cardId/move`), async () => {
      await new Promise<void>((resolve) => {
        state.answerMove = resolve;
      });
    }),
    ...kanbanHandlers(kanban),
  ];
  return { kanban, state, handlers };
}

describe("a moved card", () => {
  it("is not put back by a read of its columns that was on its way when it was moved", async () => {
    const { kanban, state, handlers } = heldBoard();
    const { user, queryClient } = await renderLoopPage("", "in_progress", {}, handlers);
    const column = (name: string) => screen.findByRole("region", { name: `Column ${name}` });
    const backlog = await column("Backlog");
    await waitFor(() => {
      expect(titles(backlog)).toEqual(["Rotate the signing key", "Expire idle sessions"]);
    });

    // The columns are read again (a change elsewhere, a refresh), and each read waits.
    state.holdReads = true;
    void queryClient.invalidateQueries({ queryKey: keys.loopCardsPrefix(BOARD_ID, LOOP_ID) });
    await waitFor(() => expect(state.reads.length).toBeGreaterThanOrEqual(COLUMNS.length));
    state.holdReads = false;

    await user.click(
      within(backlog).getByRole("button", { name: "Actions for Rotate the signing key" }),
    );
    await user.click(screen.getByRole("menuitem", { name: "Move to In Progress" }));
    const progress = await column("In Progress");
    expect(titles(progress)).toEqual(["Rotate the signing key"]);
    expect(titles(backlog)).toEqual(["Expire idle sessions"]);

    // The reads answer with the columns as they were before the move.
    const sent = state.reads.length;
    for (const answer of state.reads) answer();
    await waitFor(() => expect(state.answered).toBe(sent));
    await waitFor(() => {
      expect(queryClient.isFetching({ queryKey: keys.loopCardsPrefix(BOARD_ID, LOOP_ID) })).toBe(0);
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(titles(progress)).toEqual(["Rotate the signing key"]);
    expect(titles(backlog)).toEqual(["Expire idle sessions"]);

    // The move is saved, still checked against the version the card was read with.
    state.answerMove();
    await waitFor(() => {
      expect(kanban.writes).toContainEqual({
        route: `POST ${LOOP_PATH}/cards/card-1/move`,
        body: { version: 3, list_id: "list-2", position: 0 },
      });
    });
    await waitFor(() => {
      expect(kanban.cards.find((card) => card.id === "card-1")?.list_id).toBe("list-2");
    });
    expect(titles(progress)).toEqual(["Rotate the signing key"]);
    expect(titles(backlog)).toEqual(["Expire idle sessions"]);
  });
});
