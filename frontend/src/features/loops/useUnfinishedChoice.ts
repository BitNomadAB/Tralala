import { useState } from "react";
import type { OpenDeliveryTicket } from "@/lib/types";
import { choiceFields, undecided, type OpenChoices } from "./openChoices";

/** Whether two lists of ids hold the same ids, in any order. */
function sameIds(a: readonly string[], b: readonly string[]): boolean {
  const left = new Set(a);
  const right = new Set(b);
  return left.size === right.size && [...left].every((id) => right.has(id));
}

const NONE: OpenChoices = {};

/**
 * The person's Done or Not done for each Ticket that is not completed, bound to the ones shown when
 * they chose. When the list changes (a refetch, or the server's `409 unfinished_changed` that makes
 * the dialog fetch it again), every choice lapses: the new list holds the button up again until the
 * person has chosen for each Ticket on it. `fields` is what the completion request carries
 * (`choiceFields`).
 */
export function useUnfinishedChoice(unfinished: readonly OpenDeliveryTicket[]) {
  const [made, setMade] = useState<{ for: readonly string[]; choices: OpenChoices } | null>(null);
  const shown = unfinished.map((ticket) => ticket.id);
  const choices = made !== null && sameIds(made.for, shown) ? made.choices : NONE;
  return {
    choices,
    /** Whether every Ticket shown has a choice. */
    decided: unfinished.length > 0 && undecided(unfinished, choices).length === 0,
    setChoices: (next: OpenChoices) => {
      setMade({ for: shown, choices: next });
    },
    fields: choiceFields(unfinished, choices),
  };
}
