import { describe, expect, it } from "vitest";
import { choiceFields, chosen, everyOne, undecided } from "@/features/loops/openChoices";
import type { OpenDeliveryTicket } from "@/lib/types";

function open(id: string): OpenDeliveryTicket {
  return { id, ticket_key: null, title: id, completed_at: null, archived_at: null };
}

const OPEN = [open("card-7"), open("card-8")];

describe("the choices a person makes for the Tickets not completed", () => {
  it("counts a Ticket as undecided until it has a choice, and lists the ids by choice", () => {
    expect(undecided(OPEN, {}).map((ticket) => ticket.id)).toEqual(["card-7", "card-8"]);
    const choices = { "card-8": "not_done", "card-7": "done" } as const;
    expect(undecided(OPEN, choices)).toEqual([]);
    expect(chosen(OPEN, choices, "done")).toEqual(["card-7"]);
    expect(chosen(OPEN, choices, "not_done")).toEqual(["card-8"]);
    // A choice for a Ticket that is no longer open is not sent.
    expect(chosen(OPEN.slice(0, 1), choices, "not_done")).toEqual([]);
  });

  it("sends nothing chosen until every Ticket has an answer", () => {
    expect(choiceFields(OPEN, { "card-7": "done" })).toEqual({ accept_unfinished: false });
    expect(choiceFields([], {})).toEqual({ accept_unfinished: false });
  });

  it("sends the ones called done and, with accept_unfinished, the ones left", () => {
    expect(choiceFields(OPEN, { "card-7": "done", "card-8": "not_done" })).toEqual({
      completed_tickets: ["card-7"],
      accept_unfinished: true,
      unfinished_ids: ["card-8"],
    });
    expect(choiceFields(OPEN, everyOne(OPEN, "done"))).toEqual({
      completed_tickets: ["card-7", "card-8"],
      accept_unfinished: false,
    });
    expect(choiceFields(OPEN, everyOne(OPEN, "not_done"))).toEqual({
      accept_unfinished: true,
      unfinished_ids: ["card-7", "card-8"],
    });
  });
});
