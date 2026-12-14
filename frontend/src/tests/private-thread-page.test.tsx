import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { boardThread } from "./msw/boardDiscussions";
import { CLOSED_AT } from "./msw/discussionThread";
import {
  PRIVATE_TITLE,
  privateSummary,
  privateThread,
  QUESTION_ID,
  QUESTION_TITLE,
} from "./msw/privateThreads";
import { BOARD_PAGE_URL, BOARD_URL, renderDiscussion } from "./renderDiscussion";

const SILENT = {
  status: "closed",
  state: "closed",
  closed_by_silence: true,
  closed_at: CLOSED_AT,
} as const;

async function section() {
  return within(await screen.findByRole("region", { name: /^Private threads/ }));
}

describe("a question's private threads", () => {
  it("lists them under the question with Open or Closed, who opened them, the replies and a link", async () => {
    const question = boardThread({
      private_threads: [
        privateSummary("private-a", "Licence wording, between us"),
        privateSummary("private-b", "The old footer", { status: "closed", state: "closed" }),
      ],
    });
    await renderDiscussion(question, BOARD_PAGE_URL);
    const list = (await section()).getByRole("list", { name: "Private threads" });
    const open = within(list).getByRole("link", { name: /Licence wording, between us/ });
    expect(open).toHaveAttribute("href", `${BOARD_URL}/discussions/private-a`);
    expect(open).toHaveTextContent("Open");
    const [first] = within(list).getAllByRole("listitem");
    if (!first) throw new Error("a row is expected");
    expect(first).toHaveTextContent("Opened by Ada Member (person)");
    expect(first).toHaveTextContent("No replies");
    expect(within(first).getByRole("button", { name: "Copy thread id private-" })).toBeVisible();
    expect(within(list).getByRole("link", { name: /The old footer/ })).toHaveTextContent("Closed");
    expect(within(list).queryByText("Private")).toBeNull();
    expect((await section()).getByRole("button", { name: "Open a private thread" })).toBeVisible();
  });

  it("says in one line that none was opened yet", async () => {
    await renderDiscussion(boardThread(), BOARD_PAGE_URL);
    const shown = await section();
    expect(
      shown.getByText("No private thread has been opened out of this question."),
    ).toBeVisible();
    expect(shown.queryByRole("list")).toBeNull();
  });

  it("is not shown under a private thread, which is no question of its own", async () => {
    await renderDiscussion(privateThread(), BOARD_PAGE_URL);
    expect(screen.queryByRole("region", { name: /^Private threads/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Open a private thread" })).toBeNull();
  });
});

describe("a private thread's header", () => {
  it("is marked Private, links to its question and names who takes part by kind", async () => {
    await renderDiscussion(privateThread(), BOARD_PAGE_URL);
    const heading = screen.getByRole("heading", { level: 1, name: PRIVATE_TITLE });
    const head = heading.parentElement;
    if (head === null) throw new Error("the heading has no head");
    expect(within(head).getByText("Private")).toBeVisible();
    const link = await within(head).findByRole("link", { name: QUESTION_TITLE });
    expect(link).toHaveAttribute("href", `${BOARD_URL}/discussions/${QUESTION_ID}`);
    expect(within(head).getByText(/^Follow-up to/)).toBeVisible();
    expect(
      within(head).getByText(
        "Taking part: Ada Member (person), Grace Hopper (person), codex-desktop (key), Coordinator (agent)",
      ),
    ).toBeVisible();
    expect(within(head).queryByText("Closed after seven days without activity")).toBeNull();
  });

  it("still links to its question when its answer carries no title for it", async () => {
    await renderDiscussion(privateThread({ parent_title: null }), BOARD_PAGE_URL);
    expect(screen.getByRole("link", { name: "the question" })).toHaveAttribute(
      "href",
      `${BOARD_URL}/discussions/${QUESTION_ID}`,
    );
  });

  it("counts who takes part in the line under the question and in the rail", async () => {
    await renderDiscussion(privateThread(), BOARD_PAGE_URL);
    expect(screen.getByText("Asked by Ada Member · 4 taking part · no round yet")).toBeVisible();
    const facts = screen.getByRole("group", { name: "Facts" });
    expect(within(facts).getByText("Taking part").nextElementSibling).toHaveTextContent("4");
    expect(within(facts).queryByText("Agents")).toBeNull();
  });

  it("keeps the round facts when a round ran", async () => {
    await renderDiscussion(privateThread({ round_count: 1 }), BOARD_PAGE_URL);
    expect(screen.getByText("Asked by Ada Member · 4 taking part · round 1 of 4")).toBeVisible();
  });

  it("says it is closed after seven days without activity, in the head and the rail", async () => {
    await renderDiscussion(privateThread(SILENT), BOARD_PAGE_URL);
    const heading = screen.getByRole("heading", { level: 1, name: PRIVATE_TITLE });
    const head = heading.parentElement;
    if (head === null) throw new Error("the heading has no head");
    expect(within(head).getByText("Closed after seven days without activity")).toBeVisible();
    const status = screen.getByRole("group", { name: "Status" });
    expect(within(status).getByText("Closed after seven days without activity")).toBeVisible();
    expect(within(head).getByRole("button", { name: "Reopen" })).toBeVisible();
  });

  it("is closed by a signed-in person who did not open it", async () => {
    const { api, user } = await renderDiscussion(
      privateThread({ opened_by_me: false }),
      BOARD_PAGE_URL,
    );
    await user.click(screen.getByRole("button", { name: "Close discussion" }));
    const dialog = await screen.findByRole("dialog", { name: "Close this discussion?" });
    await user.click(within(dialog).getByRole("button", { name: "Close discussion" }));
    expect(await screen.findByRole("button", { name: "Reopen" })).toBeVisible();
    expect(api.state.bodies.filter((entry) => entry.route === "close")).toHaveLength(1);
    const status = screen.getByRole("group", { name: "Status" });
    expect(within(status).getByText("Closed")).toBeVisible();
  });
});
