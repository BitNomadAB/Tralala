import { ChevronLeft, ExternalLink, X } from "lucide-react";
import type { ReactElement, ReactNode, Ref } from "react";
import type { Discussion } from "@/lib/types";
import { cn } from "@/lib/utils";
import type { ViewHost } from "@/lib/viewHost";
import { askedLine } from "./discussionRules";
import { PrivateMark } from "./PrivateMark";
import { isPrivate } from "./privateThreadRules";

const ICON_BUTTON =
  "inline-flex items-center gap-1.5 rounded-md border border-transparent px-2 py-[5px] text-[13px] text-[var(--muted-foreground)] hover:bg-[var(--surface-raised)] hover:text-[var(--foreground)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)]";

const TITLE =
  "m-0 mt-2.5 max-w-[40ch] text-balance text-[24px] font-semibold leading-tight tracking-[-0.01em] text-[var(--foreground)]";

/**
 * The discussion's head, the Ticket head's shape: Back to the Ticket (Back to the board for a
 * discussion on the board), the Ticket's key and "Discussion" (with the mark Private on a private
 * thread), Open as page and Close where the
 * host offers them; the question as the view's heading, or on the board the title with the
 * question under it; the line "Asked by … · n agents · round r of max", then the sign and the
 * actions.
 * The heading takes focus from a script (`headingRef`, tabIndex -1): when the view opens over the
 * Kanban, and when an action took away the control that had focus.
 */
export function DiscussionHead({
  discussion,
  viewMode = "you",
  level,
  headingRef,
  titleWrap = (heading) => heading,
  host,
  onBack,
  onOpenPage,
  onClose,
  children,
}: {
  discussion: Discussion;
  /** Whether the viewer is reading the plain human view ("you") or the full AI view ("raw"). */
  viewMode?: "you" | "raw" | undefined;
  /** h1 on the page, h2 inside the dialog and on the Discussions page. */
  level: 1 | 2;
  headingRef?: Ref<HTMLHeadingElement> | undefined;
  titleWrap?: ((heading: ReactElement) => ReactElement) | undefined;
  host: ViewHost;
  onBack?: (() => void) | undefined;
  onOpenPage?: (() => void) | undefined;
  onClose?: (() => void) | undefined;
  /** The sign and the actions row. */
  children: ReactNode;
}) {
  const Heading = level === 1 ? "h1" : "h2";
  const onBoard = discussion.card_id === null;
  const shownGoal =
    viewMode === "raw" ? discussion.goal : (discussion.human_goal ?? discussion.goal);
  return (
    <div
      className={cn(
        "border-b border-[var(--border-soft)] bg-[var(--background)] px-4 sm:px-7",
        host === "page" ? "pt-6" : "pt-[18px]",
      )}
    >
      <div className="flex flex-wrap items-center gap-2.5 text-[13px]">
        {onBack ? (
          <button type="button" className={cn(ICON_BUTTON, "-ml-2")} onClick={onBack}>
            <ChevronLeft size={15} aria-hidden="true" />
            <span>{onBoard ? "Back to the board" : "Back to the Ticket"}</span>
          </button>
        ) : null}
        {discussion.ticket_key ? (
          <span className="font-mono text-[12.5px] text-[var(--muted-foreground)]">
            {discussion.ticket_key}
          </span>
        ) : null}
        <span className="text-[var(--muted-foreground)]">
          {discussion.ticket_key ? "· " : null}
          <b className="font-medium text-[var(--foreground)]">Discussion</b>
        </span>
        {isPrivate(discussion) ? <PrivateMark /> : null}
        <span className="flex-1" />
        {onOpenPage ? (
          <button type="button" className={ICON_BUTTON} onClick={onOpenPage}>
            <ExternalLink size={15} aria-hidden="true" />
            <span>Open as page</span>
          </button>
        ) : null}
        {onClose ? (
          <button type="button" aria-label="Close dialog" className={ICON_BUTTON} onClick={onClose}>
            <X size={15} aria-hidden="true" />
          </button>
        ) : null}
      </div>
      {titleWrap(
        <Heading ref={headingRef} tabIndex={-1} className={TITLE}>
          {onBoard ? discussion.title : shownGoal}
        </Heading>,
      )}
      {onBoard ? (
        <p className="m-0 mt-2 max-w-[62ch] text-[16px] leading-normal text-[var(--foreground)]">
          {shownGoal}
        </p>
      ) : null}
      <p className="m-0 mt-2 text-[13.5px] text-[var(--muted-foreground)]">
        {askedLine(discussion)}
      </p>
      {children}
    </div>
  );
}
