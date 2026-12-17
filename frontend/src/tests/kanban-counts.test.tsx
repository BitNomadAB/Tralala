import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { matchShownText } from "@/features/loops/useLoopCards";
import { ticketCard } from "./msw/cards";
import { kanbanHandlers } from "./msw/kanban";
import { COLUMNS } from "./msw/ticketView";
import { renderLoopPage } from "./renderLoopPage";

/** `count` Tickets in the Backlog, "Ticket 1" to "Ticket {count}". */
function backlog(count: number) {
  return Array.from({ length: count }, (_, index) =>
    ticketCard({ id: `card-${index + 1}`, title: `Ticket ${index + 1}`, ticket_key: null }),
  );
}

describe("the Kanban's counts", () => {
  it("say a filter's true number of matches, and how many of them are shown when cut", () => {
    expect(matchShownText(250, 200)).toBe("250 Tickets match, 200 are shown");
    expect(matchShownText(4, 4)).toBe("4 Tickets match");
  });

  it("show a column's true count and say when it shows only part of its Tickets", async () => {
    const server = { lists: [...COLUMNS], cards: backlog(250), writes: [] };
    const { user } = await renderLoopPage("", "in_progress", {}, kanbanHandlers(server));
    const column = await screen.findByRole("region", { name: "Column Backlog" });
    // The heading reads the column's name and its count together.
    const heading = await within(column).findByRole(
      "heading",
      { name: /^Backlog\s*250$/ },
      { timeout: 10_000 },
    );
    expect(heading).toBeVisible();
    expect(within(column).getByText("200 of 250 Tickets are shown.")).toBeVisible();
    const progress = screen.getByRole("region", { name: "Column In Progress" });
    expect(within(progress).queryByText(/are shown/)).toBeNull();

    await user.type(screen.getByRole("textbox", { name: "Filter tickets" }), "ticket");
    expect(
      await screen.findByText("250 Tickets match, 200 are shown", {}, { timeout: 10_000 }),
    ).toBeVisible();
  }, 30_000);
});
