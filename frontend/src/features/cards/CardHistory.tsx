import { Avatar } from "@/components/ui/avatar";
import { SkeletonRows } from "@/components/ui/placeholder";
import { describeError } from "@/lib/describeError";
import type { ActivityEntry } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";
import { TabPlaceholder } from "./TabPlaceholder";
import { historyLine, whoText } from "./ticketText";

/**
 * The Ticket's history as event rows, newest first: whoever did it, what they did and when. A
 * person or an agent the board knows is named; anyone else by what they are. Until the history has
 * come its place holds rows, so "No history yet" is said only of a history that is empty.
 */
export function CardHistory({
  entries,
  error,
  shown,
  nameOf,
}: {
  /** Undefined until the history has answered. */
  entries: readonly ActivityEntry[] | undefined;
  /** Why the history could not be read, when it could not. */
  error: unknown;
  /** The History tab is the one on screen. */
  shown: boolean;
  /** The name of a person or an agent on the board, or null. */
  nameOf: (actorId: string) => string | null;
}) {
  if (entries === undefined) {
    if (error) {
      return (
        <p role="alert" className="m-0 text-sm text-[var(--destructive)]">
          {describeError(error, "Could not read the history.")}
        </p>
      );
    }
    return (
      <TabPlaceholder shown={shown} what="the history">
        <SkeletonRows count={3} />
      </TabPlaceholder>
    );
  }
  if (entries.length === 0) {
    return <p className="m-0 text-sm text-[var(--foreground-faint)]">No history yet.</p>;
  }
  return (
    <ul aria-label="History" className="m-0 grid list-none gap-3 p-0">
      {entries.slice(0, 20).map((entry) => {
        const name = nameOf(entry.actor_id);
        return (
          <li
            key={entry.id}
            className="grid grid-cols-[22px_minmax(0,1fr)] items-start gap-2.5 text-sm"
          >
            <Avatar name={name ?? whoText(entry.actor_type)} size="sm" />
            <div>
              {historyLine(entry, name)}
              <div className="text-xs tabular-nums text-[var(--foreground-faint)]">
                {formatDateTime(entry.timestamp)}
              </div>
            </div>
          </li>
        );
      })}
    </ul>
  );
}
