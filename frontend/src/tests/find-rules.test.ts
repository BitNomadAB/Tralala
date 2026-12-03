import { describe, expect, it } from "vitest";
import {
  boardsText,
  directHref,
  findGroups,
  findText,
  nextActive,
  resultAnnouncement,
} from "@/features/find/findRules";
import { boardHit, directTicket, discussionHit, emptyFind, ticketHit } from "./msw/find";

describe("findText", () => {
  it("asks about trimmed text of two characters or more, and nothing shorter", () => {
    expect(findText("")).toBeNull();
    expect(findText("   ")).toBeNull();
    expect(findText(" a ")).toBeNull();
    expect(findText(" ab ")).toBe("ab");
    expect(findText("x".repeat(250))).toHaveLength(200);
  });
});

describe("directHref", () => {
  it("opens a Ticket on its page and a Loop on its Kanban", () => {
    expect(directHref(directTicket())).toBe("/boards/board-1/loops/loop-1/tickets/card-1");
    expect(directHref(directTicket({ type: "loop", card_id: null, ticket_key: null }))).toBe(
      "/boards/board-1/loops/loop-1",
    );
  });

  it("opens a POC decision on its Loop's Decisions tab", () => {
    const hit = directTicket({ type: "poc_decision", poc_decision_id: "poc-1", poc_key: "P-1" });
    expect(directHref(hit)).toBe("/boards/board-1/loops/loop-1?tab=decisions");
  });

  it("opens a discussion on its Ticket's page, or on the board without a Ticket", () => {
    const onTicket = directTicket({ type: "discussion", discussion_id: "thread-1" });
    expect(directHref(onTicket)).toBe(
      "/boards/board-1/loops/loop-1/tickets/card-1/discussions/thread-1",
    );
    const onBoard = directTicket({
      type: "discussion",
      loop_id: null,
      card_id: null,
      discussion_id: "thread-1",
    });
    expect(directHref(onBoard)).toBe("/boards/board-1/discussions/thread-1");
  });

  it("is null when the answer lacks what the address needs", () => {
    expect(directHref(directTicket({ loop_id: null }))).toBeNull();
    expect(directHref(directTicket({ type: "discussion", discussion_id: null }))).toBeNull();
  });
});

describe("findGroups", () => {
  it("leaves out empty groups and keeps the order Go to, Boards, discussions, Tickets", () => {
    expect(findGroups(emptyFind("ab"))).toEqual([]);
    const groups = findGroups({
      ...emptyFind("ab"),
      direct: [directTicket()],
      tickets: [ticketHit()],
    });
    expect(groups.map((group) => group.heading)).toEqual(["Go to", "Mentioned in other Tickets"]);
    const all = findGroups({
      ...emptyFind("ab"),
      direct: [directTicket()],
      boards: [boardHit()],
      discussions: [discussionHit()],
      tickets: [ticketHit()],
    });
    expect(all.map((group) => group.heading)).toEqual([
      "Go to",
      "Boards",
      "Mentioned in discussions",
      "Mentioned in other Tickets",
    ]);
    expect(findGroups({ ...emptyFind("ab"), boards: [boardHit()] })).toHaveLength(1);
  });

  it("opens a board on its page, with its description and a status that is not active", () => {
    const [boards] = findGroups({
      ...emptyFind("ab"),
      boards: [
        boardHit(),
        boardHit({ board_id: "board-4", description: "  ", status: "archived" }),
        boardHit({ board_id: "board-5", status: "migration_failed" }),
      ],
      boards_truncated: true,
    });
    expect(boards?.cut).toBe("first 3 shown");
    expect(boards?.rows[0]).toEqual({
      id: "board-0",
      href: "/boards/board-3",
      key: null,
      title: "Search platform",
      mark: null,
      facts: [],
      detail: "Where the search work is planned",
    });
    expect(boards?.rows[1]).toMatchObject({
      href: "/boards/board-4",
      mark: "Archived",
      detail: null,
    });
    expect(boards?.rows[2]?.mark).toBe("Migration failed");
  });

  it("names each row's board and says what it is or why it matched", () => {
    const [direct, discussions, tickets] = findGroups({
      ...emptyFind("ab"),
      direct: [directTicket()],
      discussions: [discussionHit({ status: "closed", reason: "refers_to_ticket" })],
      tickets: [ticketHit({ found_in: "comment" })],
    });
    expect(direct?.rows[0]).toMatchObject({
      key: "GL014-SO03-001",
      title: "The search field",
      facts: ["Ticket", "Roadmap"],
    });
    expect(discussions?.rows[0]?.facts).toEqual(["Roadmap", "Closed", "Refers to the Ticket"]);
    expect(discussions?.rows[0]?.href).toBe("/boards/board-1/discussions/thread-1");
    expect(tickets?.rows[0]).toMatchObject({
      key: "OP001-SO01-004",
      href: "/boards/board-2/loops/loop-2/tickets/card-2",
      facts: ["Operations", "In a comment"],
    });
  });

  it("says when the server cut a group short", () => {
    const [discussions, tickets] = findGroups({
      ...emptyFind("ab"),
      discussions: [discussionHit()],
      discussions_truncated: true,
      tickets: [ticketHit(), ticketHit({ card_id: "card-3" })],
      tickets_truncated: false,
    });
    expect(discussions?.cut).toBe("first 1 shown");
    expect(tickets?.cut).toBeNull();
  });

  it("drops a direct hit it cannot open and gives every row its own id", () => {
    const [direct] = findGroups({
      ...emptyFind("ab"),
      direct: [directTicket({ card_id: null }), directTicket(), directTicket({ board_id: "b-2" })],
    });
    expect(direct?.rows.map((row) => row.id)).toEqual(["direct-1", "direct-2"]);
  });
});

describe("boardsText and resultAnnouncement", () => {
  it("speaks of the boards only when more exist than were read", () => {
    expect(boardsText(emptyFind("ab"))).toBeNull();
    expect(boardsText({ ...emptyFind("ab"), board_count: 25, truncated: true })).toBe(
      "Only the first 25 boards were searched.",
    );
  });

  it("counts the rows, or says No match", () => {
    expect(resultAnnouncement(0)).toBe("No match");
    expect(resultAnnouncement(1)).toBe("1 result");
    expect(resultAnnouncement(4)).toBe("4 results");
  });
});

describe("nextActive", () => {
  it("steps with Up and Down and stops at the ends", () => {
    expect(nextActive("ArrowDown", 0, 3)).toBe(1);
    expect(nextActive("ArrowDown", 2, 3)).toBe(2);
    expect(nextActive("ArrowUp", 0, 3)).toBe(0);
    expect(nextActive("ArrowUp", 2, 3)).toBe(1);
  });

  it("leaves Home, End and other keys to the text, and moves nothing without rows", () => {
    expect(nextActive("Home", 2, 3)).toBeNull();
    expect(nextActive("End", 0, 3)).toBeNull();
    expect(nextActive("ArrowDown", 0, 0)).toBeNull();
  });
});
