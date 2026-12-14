import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import { TICKET_KEY_CLASS } from "./ticketKeyStyle";

/**
 * A Ticket's key as every list shows it: bold, in the code font and the text's own colour. The size
 * comes from the row around it unless `className` sets one.
 */
export function TicketKey({
  children,
  className,
}: {
  children: ReactNode;
  className?: string | undefined;
}) {
  return <span className={cn(TICKET_KEY_CLASS, className)}>{children}</span>;
}
