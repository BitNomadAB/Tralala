import type { BoardList, Card } from "@/lib/types";
import { columnsInOrder } from "./ticketRules";

/** The most a reason holds once trimmed, as the server counts it (`RETURN_REASON_MAX_CHARS`). */
export const RETURN_REASON_MAX = 2000;

/** What the dialog says when the reason is left blank, as the server's refusal says it. */
export const REASON_REQUIRED = "Say why the work is sent back.";

/** A column named Done (trimmed, any case): work is never sent back from it. */
export function isDoneName(name: string): boolean {
  return name.trim().toLowerCase() === "done";
}

/** The Loop's review column among its active columns, or null when none is marked. */
export function reviewColumn(lists: readonly BoardList[]): BoardList | null {
  return columnsInOrder(lists).find((list) => list.is_review) ?? null;
}

/**
 * Whether "Send back" is offered: only where the server takes it (`services/ticket_returns.py`).
 * The viewer is a signed-in person, the Loop takes changes, the Ticket is delivery work (a QA task
 * is decided in the Loop's QA), it is not archived, and it stands in the Loop's review column,
 * which is not a column named Done. A completed Ticket in the review column may be sent back too;
 * the server reopens it.
 */
export function canSendBack(
  card: Pick<Card, "kind" | "archived_at" | "list_id">,
  lists: readonly BoardList[],
  { signedIn, readOnly }: { signedIn: boolean; readOnly: boolean },
): boolean {
  if (!signedIn || readOnly || card.kind === "qa" || card.archived_at !== null) return false;
  const review = reviewColumn(lists);
  return review !== null && review.id === card.list_id && !isDoneName(review.name);
}

/** The first column, where a Ticket sent back goes, by name; a plain word while it is not known. */
export function firstColumnName(lists: readonly BoardList[]): string {
  return columnsInOrder(lists)[0]?.name ?? "the first column";
}
