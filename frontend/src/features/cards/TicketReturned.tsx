import { Undo2 } from "lucide-react";
import { ToneMark } from "@/components/ui/chip";
import type { TicketReturn } from "@/lib/types";
import { formatDate, formatDateTime } from "@/lib/utils";

/** How much of the reason a card's hover shows; the Ticket shows all of it. */
const HOVER_CHARACTERS = 140;

function shortened(text: string): string {
  return text.length > HOVER_CHARACTERS ? `${text.slice(0, HOVER_CHARACTERS - 1)}…` : text;
}

/**
 * "Sent back" at the top of a Ticket whose work a person sent back: who, when, and the reason in
 * their own words, as plain text (it is never rendered as Markdown). It stays until the Ticket is
 * completed again.
 */
export function ReturnedNotice({ returned }: { returned: TicketReturn }) {
  return (
    <section
      aria-label="Sent back"
      className="mb-6 grid gap-1.5 rounded-md border border-[var(--border)] border-l-4 border-l-[var(--warning)] bg-[var(--surface-raised)] px-3 py-2.5 text-sm"
    >
      <p className="m-0 flex items-center gap-1.5 font-semibold text-[var(--foreground)]">
        <Undo2 size={15} aria-hidden="true" />
        Sent back by {returned.actor_name}
      </p>
      <p className="m-0 whitespace-pre-wrap break-words text-[var(--foreground)]">
        {returned.reason}
      </p>
      <p className="m-0 text-xs text-[var(--muted-foreground)]">
        <time dateTime={returned.created_at}>{formatDateTime(returned.created_at)}</time> · It stays
        marked until the Ticket is completed again.
      </p>
    </section>
  );
}

/**
 * "Sent back" on a Kanban card while its work is sent back: the word with a dot that only repeats
 * it, and on hover, for a screen reader too, who sent it back, when, and the start of the reason.
 */
export function ReturnedChip({ returned }: { returned: TicketReturn | null }) {
  if (returned === null) return null;
  return (
    <ToneMark
      tone="warning"
      word="Sent back"
      compact
      title={`Sent back by ${returned.actor_name} on ${formatDate(returned.created_at)}: ${shortened(returned.reason)}`}
    />
  );
}
