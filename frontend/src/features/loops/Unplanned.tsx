import type { UnplannedTicket } from "@/lib/types";
import { openUnplanned } from "./loopUi";

/**
 * The completion dialog's note on open work outside the plan: a warning, never a blocker. The
 * dialog passes the Tickets from the readiness it waited for, so the note is there with the buttons.
 */
export function UnplannedWarning({ tickets }: { tickets: UnplannedTicket[] }) {
  const open = openUnplanned(tickets);
  if (open.length === 0) return null;
  return (
    <p className="text-xs text-[var(--warning)]">
      {open.length} Ticket(s) outside the plan are still open (
      {open.map((ticket) => ticket.key ?? ticket.title).join(", ")}). They do not block acceptance;
      once the Loop is completed, what is left of them is marked Not done.
    </p>
  );
}
