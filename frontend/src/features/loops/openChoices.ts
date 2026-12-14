import type { OpenDeliveryTicket } from "@/lib/types";

/** What the person says happened to an open Ticket when they accept the implementation. */
export type OpenChoice = "done" | "not_done";

/** The choice made for each open Ticket, by Ticket id; a Ticket without one is undecided. */
export type OpenChoices = Readonly<Partial<Record<string, OpenChoice>>>;

/** The open Tickets nobody has chosen for yet: they hold the acceptance up. */
export function undecided(
  tickets: readonly OpenDeliveryTicket[],
  choices: OpenChoices,
): OpenDeliveryTicket[] {
  return tickets.filter((ticket) => choices[ticket.id] === undefined);
}

/**
 * The ids of the open Tickets the person chose `choice` for, in the order they are listed. A choice
 * for a Ticket that is no longer open is left out, so the acceptance only names what the dialog
 * shows.
 */
export function chosen(
  tickets: readonly OpenDeliveryTicket[],
  choices: OpenChoices,
  choice: OpenChoice,
): string[] {
  return tickets.filter((ticket) => choices[ticket.id] === choice).map((ticket) => ticket.id);
}

/** The same choice for every open Ticket: what "All done" and "All not done" set. */
export function everyOne(tickets: readonly OpenDeliveryTicket[], choice: OpenChoice): OpenChoices {
  return Object.fromEntries(tickets.map((ticket) => [ticket.id, choice]));
}

/** What the completion request carries of the choices. */
export interface ChoiceFields {
  /** The open Tickets the person says are done: the acceptance completes them. */
  completed_tickets?: string[];
  accept_unfinished: boolean;
  /** The open Tickets the person leaves as not done, with `accept_unfinished`. */
  unfinished_ids?: string[];
}

/**
 * The completion request's fields for the choices: once every open Ticket has one, the ones called
 * done and, with `accept_unfinished`, the ones left. Together they are every open Ticket the
 * dialog showed, which the server compares with the Tickets not completed when it saves
 * (`409 unfinished_changed` when they differ). Until then nothing is chosen, and the dialog holds
 * the acceptance up.
 */
export function choiceFields(
  tickets: readonly OpenDeliveryTicket[],
  choices: OpenChoices,
): ChoiceFields {
  if (tickets.length === 0 || undecided(tickets, choices).length > 0) {
    return { accept_unfinished: false };
  }
  const done = chosen(tickets, choices, "done");
  const left = chosen(tickets, choices, "not_done");
  return {
    ...(done.length > 0 ? { completed_tickets: done } : {}),
    ...(left.length > 0
      ? { accept_unfinished: true, unfinished_ids: left }
      : { accept_unfinished: false }),
  };
}
