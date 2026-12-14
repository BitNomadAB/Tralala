import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { ToneMark } from "@/components/ui/chip";
import { formatDateTime } from "@/lib/utils";
import {
  openedByText,
  repliesText,
  shortTitle,
  type DiscussionRowItem,
} from "./discussionRowRules";
import { UNREAD } from "./inboxRules";
import { PrivateMark } from "./PrivateMark";
import { ThreadIdButton } from "./ThreadIdButton";

// The spaces keep the row's text readable when it is copied; the flex gap spaces it on screen.
const SEPARATOR = (
  <span aria-hidden="true" className="text-[var(--foreground-faint)]">
    {" · "}
  </span>
);

/**
 * Discussions as rows, the same in every list: the inbox, Global threads and a board's list, a
 * Ticket's Discussions tab and a question's private threads. The first line is the row's link:
 * Unread when something in it is new for the reader, the mark, Private on a private thread, and the
 * title, cut to 80 characters; the text on the right follows it. The second line holds the
 * thread's id as a button that copies it, who opened it and as what, when, the replies, and in the
 * inbox where it belongs. The link's `::after` covers the row, so a click anywhere opens the
 * thread, while the copy button sits above it; Tab reaches the link, then the button. It knows no
 * page: the caller gives the words and `hrefFor`. On a narrow screen the text on the right and the
 * parts of the second line wrap onto lines of their own, so nothing is cut or scrolled at 320 px
 * (WCAG 1.4.10).
 */
export function DiscussionRows<Row extends DiscussionRowItem>({
  rows,
  label,
  hrefFor,
}: {
  rows: readonly Row[];
  /** The list's accessible name. */
  label: string;
  hrefFor: (row: Row) => string;
}) {
  return (
    <ul aria-label={label} className="m-0 list-none border-t border-[var(--border-soft)] p-0">
      {rows.map((row) => (
        <li
          key={row.id}
          className="relative grid grid-cols-1 items-center gap-x-4 gap-y-1.5 border-b border-[var(--border-soft)] px-1 py-3 hover:bg-[var(--surface-raised)] sm:grid-cols-[minmax(0,1fr)_auto]"
        >
          <Link
            to={hrefFor(row)}
            className="flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1 text-[15px] font-medium text-[var(--foreground)] no-underline after:absolute after:inset-0 after:rounded-md focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-[var(--ring)]"
          >
            {row.unread ? (
              <>
                <Badge tone="brand">{UNREAD}</Badge>{" "}
              </>
            ) : null}
            <ToneMark compact tone={row.mark.tone} word={row.mark.word} />
            {row.private ? (
              <>
                {" "}
                <PrivateMark />{" "}
              </>
            ) : null}
            <span className="min-w-0 [overflow-wrap:anywhere]">{shortTitle(row.title)}</span>
          </Link>
          <span className="text-[12.5px] text-[var(--foreground-faint)] sm:whitespace-nowrap">
            {row.aside}
          </span>
          <p className="col-span-full m-0 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-[12.5px] text-[var(--foreground-faint)]">
            <ThreadIdButton id={row.threadId} />
            {SEPARATOR}
            <span className="[overflow-wrap:anywhere]">{openedByText(row.openedBy)}</span>
            {SEPARATOR}
            <time dateTime={row.openedAt}>{formatDateTime(row.openedAt)}</time>
            {SEPARATOR}
            <span>{repliesText(row.replies)}</span>
            {row.where ? (
              <>
                {SEPARATOR}
                <span className="[overflow-wrap:anywhere]">{row.where}</span>
              </>
            ) : null}
          </p>
        </li>
      ))}
    </ul>
  );
}
