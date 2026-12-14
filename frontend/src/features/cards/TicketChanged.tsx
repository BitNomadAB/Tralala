import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export const TICKET_CHANGED_TEXT = "This Ticket has changed.";

/**
 * One quiet line under the Ticket's head while the Ticket was changed elsewhere since it was read,
 * with Reload, which reads it again. The line's place is always there and empty otherwise, so a
 * screen reader hears it when it appears. Reload leaves every open draft as it is.
 */
export function TicketChanged({ changed, onReload }: { changed: boolean; onReload: () => void }) {
  return (
    <div
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-1 px-4 sm:px-7",
        changed && "border-b border-[var(--border)] bg-[var(--surface-raised)] py-1.5",
      )}
    >
      <p role="status" className="m-0 text-[13px] text-[var(--muted-foreground)]">
        {changed ? TICKET_CHANGED_TEXT : ""}
      </p>
      {changed ? (
        <Button variant="quiet" size="sm" onClick={onReload}>
          <RefreshCw size={14} aria-hidden="true" />
          Reload
        </Button>
      ) : null}
    </div>
  );
}
