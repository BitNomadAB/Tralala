import { Link } from "react-router-dom";
import type { Discussion } from "@/lib/types";
import { boardDiscussionPath } from "./discussionRules";
import { CLOSED_BY_SILENCE, isPrivate, membersLine } from "./privateThreadRules";

const LINK = "text-[var(--primary)] hover:underline";

/**
 * A private thread's lines in its head: "Follow-up to" the question it came out of, as a link to
 * it named by the title the thread's own answer carries (`parent_title`, "the question" when it
 * has none), who takes part with their kind in words, and, when nobody closed it and its seven
 * days without activity ran out, that it is closed for that reason. Any other thread shows nothing
 * here.
 */
export function PrivateThreadLine({
  boardId,
  discussion,
}: {
  boardId: string;
  discussion: Discussion;
}) {
  if (!isPrivate(discussion)) return null;
  const parentId = discussion.parent_discussion_id;
  return (
    <div className="mt-1.5 grid gap-1 text-[13.5px] text-[var(--muted-foreground)]">
      {parentId === null ? null : (
        <p className="m-0">
          Follow-up to{" "}
          <Link to={boardDiscussionPath(boardId, parentId)} className={LINK}>
            {discussion.parent_title ?? "the question"}
          </Link>
        </p>
      )}
      <p className="m-0">Taking part: {membersLine(discussion.members)}</p>
      {discussion.closed_by_silence ? <p className="m-0">{CLOSED_BY_SILENCE}</p> : null}
    </div>
  );
}
