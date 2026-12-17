import { describe, expect, it } from "vitest";
import { tileLoops, waitingRows } from "@/features/boards/boardSummaries";
import { loopHref, loopNextAction, STAGE_WORDS } from "@/features/loops/loopNextAction";
import type { LoopSummary, WaitingLoop } from "@/lib/types";
import { board, summary } from "./msw/boards";

const WRITTEN = {
  info: "approved r1",
  analysis_ai: "empty",
  analysis: "empty",
  roadmap_ai: "empty",
  roadmap: "empty",
};

/** The fields a person sees: the line, the button, whether it is a decision and the tab. */
function shown(row: LoopSummary) {
  const action = loopNextAction(row);
  return [action.waiting, action.label, action.decision, action.tab];
}

describe("a Loop's next action for a person", () => {
  it("asks for the Info, then the analysis, of a draft", () => {
    expect(shown(summary("a", "A"))).toEqual(["Waits for its Info", "Write Info", false, "plan"]);
    expect(shown(summary("a", "A", { documents: WRITTEN, waiting_on: "agent" }))).toEqual([
      "Waits for the analysis",
      "Ask for analysis",
      false,
      "plan",
    ]);
  });

  it("makes a review waiting for a person a decision, and one waiting for a new document not", () => {
    expect(shown(summary("a", "A", { stage: "analysis_review", waiting_on: "person" }))).toEqual([
      "Waits for you to approve the analysis",
      "Approve analysis",
      true,
      "plan",
    ]);
    expect(shown(summary("a", "A", { stage: "analysis_review", waiting_on: "agent" }))).toEqual([
      "Waits for a new analysis",
      "Ask for analysis",
      false,
      "plan",
    ]);
    expect(shown(summary("a", "A", { stage: "roadmap_review", waiting_on: "person" }))).toEqual([
      "Waits for you to approve the RoadMap",
      "Approve RoadMap",
      true,
      "plan",
    ]);
    expect(shown(summary("a", "A", { stage: "roadmap_review", waiting_on: "agent" }))[0]).toBe(
      "Waits for a new RoadMap",
    );
  });

  it("words planning, replanning and QA", () => {
    expect(shown(summary("a", "A", { stage: "planning", waiting_on: "agent" }))).toEqual([
      "Waits for the RoadMap",
      "Ask for RoadMap",
      false,
      "plan",
    ]);
    // A RoadMap handed in keeps the Loop in planning: the server says a person reviews it.
    expect(shown(summary("a", "A", { stage: "planning", waiting_on: "person" }))).toEqual([
      "Waits for you to approve the RoadMap",
      "Approve RoadMap",
      true,
      "plan",
    ]);
    expect(shown(summary("a", "A", { stage: "replanning", waiting_on: "agent" }))[1]).toBe(
      "Ask for RoadMap",
    );
    expect(shown(summary("a", "A", { stage: "awaiting_qa" }))).toEqual([
      "Review QA before closing the Loop",
      "Review QA",
      true,
      "kanban",
    ]);
  });

  it("follows the server's order in delivery: answers, ready work, a person's task, blocked, done", () => {
    const delivery = (
      tickets: Partial<LoopSummary["tickets"]>,
      waiting: LoopSummary["waiting_on"] = "person",
    ) => shown(summary("a", "A", { stage: "in_progress", waiting_on: waiting, tickets }));
    expect(delivery({ needs_input: 2, needs_person: 3, ready: 1, total: 5 })).toEqual([
      "Waits for your answer on 2 Tickets",
      "Clear the wait",
      true,
      "kanban",
    ]);
    expect(delivery({ ready: 3, needs_person: 1, total: 3 }, "anyone")).toEqual([
      "2 Tickets ready to start",
      null,
      false,
      "kanban",
    ]);
    expect(delivery({ ready: 1, needs_person: 1, total: 2, completed: 1 })).toEqual([
      "Waits for you to confirm 1 Ticket",
      "Confirm Ticket",
      true,
      "kanban",
    ]);
    expect(delivery({ blocked: 1, total: 2, completed: 1 }, "anyone")).toEqual([
      "1 Ticket waiting for earlier work",
      null,
      false,
      "kanban",
    ]);
    expect(delivery({ total: 2, completed: 2 })).toEqual([
      "Waits for you to accept the work",
      "Accept work",
      true,
      "kanban",
    ]);
    // A plan held up for another reason the counts do not show: the server names no decision.
    expect(
      shown(
        summary("a", "A", {
          stage: "in_progress",
          person_action: null,
          tickets: { total: 2, completed: 1 },
        }),
      ),
    ).toEqual(["Waits for a person", "Open Loop", false, "kanban"]);
  });

  it("asks a person to close a Loop without a plan once every Ticket is done, and not before", () => {
    const fast = (
      stage: LoopSummary["stage"],
      tickets: Partial<LoopSummary["tickets"]>,
      waiting: LoopSummary["waiting_on"] = "person",
    ) => shown(summary("a", "A", { stage, without_plan: true, waiting_on: waiting, tickets }));
    // While something is open, the delivery lines are the same as with a plan.
    expect(fast("ready", { ready: 1, total: 1 }, "anyone")).toEqual([
      "1 Ticket ready to start",
      null,
      false,
      "kanban",
    ]);
    expect(
      fast("in_progress", { needs_input: 1, needs_person: 1, total: 2, completed: 1 }),
    ).toEqual(["Waits for your answer on 1 Ticket", "Clear the wait", true, "kanban"]);
    expect(fast("in_progress", { blocked: 1, total: 2, completed: 1 }, "anyone")[0]).toBe(
      "1 Ticket waiting for earlier work",
    );
    // Every Ticket done: the server names the one decision that closes it.
    for (const stage of ["ready", "in_progress"] as const) {
      expect(fast(stage, { total: 2, completed: 2 })).toEqual([
        "Waits for you to close the Loop",
        "Close Loop",
        true,
        "kanban",
      ]);
    }
    // Completed, it is finished like any other Loop.
    expect(fast("completed", { total: 2, completed: 2 }, "nobody")).toEqual([
      "Completed",
      null,
      false,
      "kanban",
    ]);
  });

  it("keeps a planned Loop's words when every Ticket is done", () => {
    const planned = summary("a", "A", {
      stage: "in_progress",
      waiting_on: "person",
      tickets: { total: 2, completed: 2 },
    });
    expect(shown(planned)).toEqual([
      "Waits for you to accept the work",
      "Accept work",
      true,
      "kanban",
    ]);
  });

  it("words the decision the server names, whatever the counters say", () => {
    const counted = { needs_input: 2, needs_person: 2, total: 3 };
    expect(
      shown(
        summary("a", "A", {
          stage: "in_progress",
          waiting_on: "anyone",
          person_action: null,
          tickets: { ...counted, ready: 1 },
        }),
      ),
    ).toEqual(["1 Ticket ready to start", null, false, "kanban"]);
    expect(
      shown(
        summary("a", "A", {
          stage: "in_progress",
          person_action: "accept_work",
          tickets: counted,
        }),
      ),
    ).toEqual(["Waits for you to accept the work", "Accept work", true, "kanban"]);
  });

  it("offers nothing on a finished Loop", () => {
    expect(shown(summary("a", "A", { stage: "completed", waiting_on: "nobody" }))).toEqual([
      "Completed",
      null,
      false,
      "kanban",
    ]);
    expect(shown(summary("a", "A", { stage: "cancelled", waiting_on: "nobody" }))[1]).toBeNull();
  });

  it("names every stage in a person's words and links to a tab", () => {
    expect(STAGE_WORDS.analysis_review).toBe("Analysis review");
    expect(STAGE_WORDS.roadmap_review).toBe("Planning");
    expect(STAGE_WORDS.in_progress).toBe("In progress");
    expect(loopHref("b 1", "l/1", "plan")).toBe("/boards/b%201/loops/l%2F1?tab=plan");
    expect(loopHref("b", "l")).toBe("/boards/b/loops/l");
  });
});

describe("the dashboard's rows and tiles", () => {
  const review = summary("r", "Review", { stage: "analysis_review", waiting_on: "person" });

  /** A row of `GET /loops/waiting` on board One. */
  function item(loop: LoopSummary, action: WaitingLoop["action"]): WaitingLoop {
    const kind = action === "review_decisions" ? "poc" : "next";
    return { board_id: "b1", board_name: "One", workflow_mode: "strict", kind, action, loop };
  }

  it("words each row the server names, in the server's order", () => {
    const plan = summary("p", "Plan", { stage: "planning", waiting_on: "person" });
    const closing = summary("c", "Typos", {
      stage: "in_progress",
      without_plan: true,
      tickets: { total: 3, completed: 3 },
    });
    const asks = summary("a", "Asks", {
      stage: "in_progress",
      tickets: { needs_input: 2, needs_person: 3, total: 4 },
    });
    const items = [
      item(review, "approve_analysis"),
      item(plan, "approve_roadmap"),
      item(closing, "close_loop"),
      item(asks, "clear_wait"),
      item(asks, "confirm_ticket"),
      item(closing, "accept_work"),
      item(review, "review_qa"),
    ];
    const rows = waitingRows({ items, total: items.length, boards: [], unreadable: [] });
    expect(rows.map((row) => [row.board.name, row.action.waiting, row.action.label])).toEqual([
      ["One", "Waits for you to approve the analysis", "Approve analysis"],
      ["One", "Waits for you to approve the RoadMap", "Approve RoadMap"],
      ["One", "Waits for you to close the Loop", "Close Loop"],
      ["One", "Waits for your answer on 2 Tickets", "Clear the wait"],
      ["One", "Waits for you to confirm 1 Ticket", "Confirm Ticket"],
      ["One", "Waits for you to accept the work", "Accept work"],
      ["One", "Review QA before closing the Loop", "Review QA"],
    ]);
    expect(rows.map((row) => row.action.tab)).toEqual([
      "plan",
      "plan",
      "kanban",
      "kanban",
      "kanban",
      "kanban",
      "kanban",
    ]);
    expect(waitingRows(undefined)).toEqual([]);
  });

  it("counts a board in use from the answer, and says when it could not be read", () => {
    const boards = [
      board("b1", "One"),
      board("b2", "Two", { status: "archived" }),
      board("b3", "3"),
    ];
    const answer = {
      items: [],
      total: 0,
      boards: [{ board_id: "b1", open: 2, waiting: 1 }],
      unreadable: ["b3"],
    };
    expect([...tileLoops(boards, answer, false)]).toEqual([
      ["b1", { state: "read", open: 2, waiting: 1 }],
      ["b3", { state: "failed" }],
    ]);
    expect(tileLoops(boards, undefined, false).get("b1")).toEqual({ state: "pending" });
    expect(tileLoops(boards, undefined, true).get("b1")).toEqual({ state: "failed" });
    // An archived board is read-only: nothing waits there, and its Loops are not counted.
    expect(tileLoops(boards, answer, false).has("b2")).toBe(false);
  });
});
