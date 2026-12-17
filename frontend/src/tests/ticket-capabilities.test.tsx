import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ticketCard } from "./msw/cards";
import { renderTicket } from "./renderTicket";

describe("what the Ticket view offers follows the server's answer", () => {
  it("shows the Ticket read-only when the server says so, though its Loop is open", async () => {
    await renderTicket(ticketCard({ read_only: true }), undefined, {
      loop: { stage: "in_progress" },
    });
    expect(await screen.findByRole("button", { name: "Comment" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark as waiting" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add file" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Start work" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Mark complete" })).toBeNull();
    // A read-only Ticket still takes a comment while its board is in use.
    expect(screen.getByRole("textbox", { name: "New comment" })).toBeInTheDocument();
  });

  it("offers no comment where the server takes none", async () => {
    await renderTicket(ticketCard({ read_only: true, can_comment: false }));
    expect(
      await screen.findByText("No comment can be added while the board is not in use."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Comment" })).toBeNull();
    expect(screen.queryByRole("textbox", { name: "New comment" })).toBeNull();
  });
});
