import { useId } from "react";
import { Button } from "@/components/ui/button";
import { useAnnounce } from "@/components/ui/useAnnounce";
import type { OpenDeliveryTicket } from "@/lib/types";
import { chosen, everyOne, undecided, type OpenChoice, type OpenChoices } from "./openChoices";

/** "1 delivery Ticket" or "3 delivery Tickets". */
function counted(count: number): string {
  return count === 1 ? "1 delivery Ticket" : `${String(count)} delivery Tickets`;
}

/** The line above the list: what is left to say, or what was said. */
function summary(tickets: readonly OpenDeliveryTicket[], choices: OpenChoices): string {
  if (undecided(tickets, choices).length > 0) {
    const verb = tickets.length === 1 ? "is" : "are";
    return `${counted(tickets.length)} ${verb} not completed. Say for each whether it is done.`;
  }
  const done = chosen(tickets, choices, "done").length;
  return `${String(done)} done, ${String(tickets.length - done)} not done.`;
}

const CHOICES: readonly { value: OpenChoice; label: string }[] = [
  { value: "done", label: "Done" },
  { value: "not_done", label: "Not done" },
];

/** One open Ticket with its two choices; its key and title name the pair. */
function Row({
  ticket,
  choice,
  onChoice,
  disabled,
}: {
  ticket: OpenDeliveryTicket;
  choice: OpenChoice | undefined;
  onChoice: (choice: OpenChoice) => void;
  disabled: boolean;
}) {
  const name = useId();
  const labelId = `${name}-label`;
  return (
    <li className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
      <span id={labelId} className="min-w-0 flex-1 basis-48">
        {ticket.ticket_key ? (
          <span className="font-mono text-xs font-semibold">{ticket.ticket_key}</span>
        ) : null}{" "}
        {ticket.title}
        {ticket.archived_at ? (
          <span className="text-[var(--muted-foreground)]"> (archived)</span>
        ) : null}
      </span>
      <div role="radiogroup" aria-labelledby={labelId} className="flex shrink-0 gap-4">
        {CHOICES.map((option) => (
          <label key={option.value} className="inline-flex cursor-pointer items-center gap-1.5">
            <input
              type="radio"
              className="accent-[var(--primary)]"
              name={name}
              value={option.value}
              checked={choice === option.value}
              disabled={disabled}
              onChange={() => onChoice(option.value)}
            />
            {option.label}
          </label>
        ))}
      </div>
    </li>
  );
}

/**
 * The completion dialog's list of delivery Tickets that are not completed. The plan and the work
 * part ways (work done that was never marked, work that was dropped), so the person closing the
 * work says for each one what happened: Done completes it with the acceptance, whatever the plan's
 * order, and counts as their confirmation where the work is a person's; Not done leaves it, marked
 * Not done once the Loop is completed. "All done" and "All not done" answer for every Ticket at
 * once. Until each one has an answer the acceptance is held, and the sentence `reasonId` names says
 * why.
 */
export function OpenDelivery({
  tickets,
  choices,
  onChoicesChange,
  reasonId,
  disabled,
}: {
  tickets: readonly OpenDeliveryTicket[];
  choices: OpenChoices;
  onChoicesChange: (choices: OpenChoices) => void;
  reasonId: string;
  disabled: boolean;
}) {
  const announce = useAnnounce();
  if (tickets.length === 0) return null;

  function all(choice: OpenChoice) {
    onChoicesChange(everyOne(tickets, choice));
    announce(`${counted(tickets.length)} marked ${choice === "done" ? "done" : "not done"}`);
  }

  return (
    <div className="grid gap-2 rounded-lg border border-[var(--warning)] p-3 text-sm">
      <p id={reasonId} className="m-0 font-medium">
        {summary(tickets, choices)}
      </p>
      {tickets.length > 1 ? (
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" disabled={disabled} onClick={() => all("done")}>
            All done
          </Button>
          <Button variant="outline" size="sm" disabled={disabled} onClick={() => all("not_done")}>
            All not done
          </Button>
        </div>
      ) : null}
      <ul className="m-0 grid list-none gap-1.5 p-0">
        {tickets.map((ticket) => (
          <Row
            key={ticket.id}
            ticket={ticket}
            choice={choices[ticket.id]}
            disabled={disabled}
            onChoice={(choice) => onChoicesChange({ ...choices, [ticket.id]: choice })}
          />
        ))}
      </ul>
      <p className="m-0 text-xs text-[var(--muted-foreground)]">
        Done completes the Ticket with this acceptance, whatever the plan&apos;s order, and counts
        as your confirmation where the work is a person&apos;s. Not done leaves the Ticket as it is:
        once the Loop is completed it is marked Not done and never counts as done.
      </p>
    </div>
  );
}
