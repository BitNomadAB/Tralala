import { screen, waitFor, within } from "@testing-library/react";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import type { Checklist } from "@/lib/types";
import { CARD_ID, CARD_PATH, ticketCard } from "./msw/cards";
import { apiPath, failure } from "./msw/envelope";
import { BOARD_ID } from "./msw/loops";
import { server } from "./msw/server";
import { renderTicket } from "./renderTicket";

const CHECKLIST: Checklist = {
  id: "checklist-1",
  card_id: CARD_ID,
  title: "Before release",
  position: 0,
  items: [
    {
      id: "item-a",
      checklist_id: "checklist-1",
      text: "Tell support",
      completed: false,
      position: 0,
    },
  ],
};

const OTHER: Checklist = { ...CHECKLIST, id: "checklist-2", title: "After release", items: [] };

/**
 * The Ticket with two checklists, over a server where somebody else removes "Before release" just
 * before this person's write reaches it, so the write is refused. `counted.reads` counts the reads of the card.
 */
async function renderRemovedMeanwhile() {
  const opened = await renderTicket(
    ticketCard({ checklists: [CHECKLIST, OTHER], checklist_total: 1, checklist_completed: 0 }),
  );
  const { view } = opened;
  const counted = { reads: 0 };
  const removed = (message: string) => () => {
    view.state.card = { ...view.state.card, checklists: [OTHER], checklist_total: 0 };
    return failure(404, "not_found", message);
  };
  server.use(
    // Answers nothing, so the card's own handler answers the read; this one only counts it.
    http.get(apiPath(CARD_PATH), () => {
      counted.reads += 1;
    }),
    http.post(
      apiPath(`/boards/${BOARD_ID}/checklists/checklist-1/items`),
      removed("Checklist not found"),
    ),
    http.patch(
      apiPath(`/boards/${BOARD_ID}/checklist-items/item-a`),
      removed("Checklist item not found"),
    ),
  );
  await opened.user.click(screen.getByText("More", { selector: "summary" }));
  return { ...opened, counted };
}

describe("a checklist write refused because somebody changed it meanwhile", () => {
  it("says so, reads the Ticket again and shows what the server holds", async () => {
    const { user, counted } = await renderRemovedMeanwhile();
    const list = screen.getByRole("list", { name: "Before release" });
    expect(within(list).getByRole("checkbox", { name: "Tell support" })).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "Add item to Before release" }), "Ship");
    await user.click(screen.getByRole("button", { name: "Add item to Before release" }));
    expect(await screen.findByText("Change rejected")).toBeInTheDocument();
    expect(screen.getByText("Checklist not found")).toBeInTheDocument();
    await waitFor(() => expect(counted.reads).toBeGreaterThan(0));
    await waitFor(() => expect(screen.queryByRole("list", { name: "Before release" })).toBeNull());
    expect(screen.getByRole("list", { name: "After release" })).toBeInTheDocument();
  });

  it("puts a tick of a removed item back to what the server holds", async () => {
    const { user, counted } = await renderRemovedMeanwhile();
    await user.click(screen.getByRole("checkbox", { name: "Tell support" }));
    expect(await screen.findByText("Checklist item not found")).toBeInTheDocument();
    await waitFor(() => expect(counted.reads).toBeGreaterThan(0));
    await waitFor(() =>
      expect(screen.queryByRole("checkbox", { name: "Tell support" })).toBeNull(),
    );
  });
});
