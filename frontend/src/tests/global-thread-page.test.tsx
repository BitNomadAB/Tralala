import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Discussion } from "@/lib/types";
import { BOARD_TITLE, boardThread } from "./msw/boardDiscussions";
import { board } from "./msw/boards";
import { CLOSED_AT } from "./msw/discussionThread";
import { BOARD_ID } from "./msw/loops";
import { BOARD_PAGE_URL, renderDiscussion } from "./renderDiscussion";

/** The fixture's board, answered as the global one. */
const GLOBAL = board(BOARD_ID, "Global threads", { is_global: true });

function openGlobal(thread: Discussion = boardThread()) {
  return renderDiscussion(thread, BOARD_PAGE_URL, [], { board: GLOBAL });
}

describe("a global thread", () => {
  it("opens in the board discussion's view, with Global threads leading to the Discussions page", async () => {
    await openGlobal();
    expect(screen.getByRole("heading", { level: 1, name: BOARD_TITLE })).toBeInTheDocument();
    const crumbs = screen.getByRole("navigation", { name: "Breadcrumb" });
    await waitFor(() => expect(crumbs).toHaveTextContent(`Global threads/${BOARD_TITLE}`));
    expect(within(crumbs).getByRole("link", { name: "Global threads" })).toHaveAttribute(
      "href",
      "/discussions",
    );
    expect(within(crumbs).queryByRole("link", { name: "Discussions" })).toBeNull();
    await waitFor(() => expect(document.title).toBe(`${BOARD_TITLE} · Global threads · Tralala`));
  });

  it("can be closed by the one who asked", async () => {
    const { api, user } = await openGlobal();
    await user.click(screen.getByRole("button", { name: "Close discussion" }));
    const dialog = await screen.findByRole("dialog", { name: "Close this discussion?" });
    await user.click(within(dialog).getByRole("button", { name: "Close discussion" }));
    expect(await screen.findByRole("button", { name: "Reopen" })).toBeInTheDocument();
    expect(api.state.bodies.map((entry) => entry.route)).toEqual(["close"]);
  });

  it("is not offered for closing to anyone else", async () => {
    await openGlobal(boardThread({ opened_by_me: false }));
    expect(screen.queryByRole("button", { name: "Close discussion" })).toBeNull();
  });

  it("takes a comment once it is closed", async () => {
    const closed = boardThread({ status: "closed", closed_at: CLOSED_AT, opened_by_me: false });
    const { api, user } = await openGlobal(closed);
    api.state.next.messages = closed;
    await user.type(screen.getByRole("textbox", { name: "Reply" }), "Seen it, thanks.");
    await user.click(screen.getByRole("button", { name: "Add comment" }));
    await waitFor(() => expect(api.state.bodies.map((entry) => entry.route)).toEqual(["messages"]));
    expect(api.state.bodies[0]?.body).toEqual({ content: "Seen it, thanks." });
  });
});
