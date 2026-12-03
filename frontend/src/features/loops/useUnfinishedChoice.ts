import { useState } from "react";
import type { OpenDeliveryTicket } from "@/lib/types";

/** Whether two lists of ids hold the same ids, in any order. */
function sameIds(a: readonly string[], b: readonly string[]): boolean {
  const left = new Set(a);
  const right = new Set(b);
  return left.size === right.size && [...left].every((id) => right.has(id));
}

/**
 * The person's choice to accept without the Tickets that are not done, bound to the ones shown when
 * they chose. When the list changes (a refetch, or the server's `409 unfinished_changed` that makes
 * the dialog fetch it again), the choice lapses: the new list holds the button up again until the
 * person chooses for it. `fields` is what the completion request carries: the choice and, with it,
 * the ids the person saw, which the server compares with the Tickets not done when it saves.
 */
export function useUnfinishedChoice(unfinished: readonly OpenDeliveryTicket[]) {
  const [chosenFor, setChosenFor] = useState<readonly string[] | null>(null);
  const shown = unfinished.map((ticket) => ticket.id);
  const seen =
    chosenFor !== null && shown.length > 0 && sameIds(chosenFor, shown) ? chosenFor : null;
  return {
    accepted: seen !== null,
    setAccepted: (value: boolean) => {
      setChosenFor(value ? shown : null);
    },
    fields:
      seen !== null
        ? { accept_unfinished: true, unfinished_ids: [...seen] }
        : { accept_unfinished: false },
  };
}
