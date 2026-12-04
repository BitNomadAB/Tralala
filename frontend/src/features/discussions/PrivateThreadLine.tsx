import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { QuietPlaceholder, SkeletonLine } from "@/components/ui/placeholder";
import { answered } from "@/lib/answered";
import { api } from "@/lib/api";
import { keys } from "@/lib/queries";
import type { Discussion } from "@/lib/types";
import { boardDiscussionPath } from "./discussionRules";
import { CLOSED_BY_SILENCE, isPrivate, membersLine } from "./privateThreadRules";

const LINK = "text-[var(--primary)] hover:underline";

/**
 * A private thread's lines in its head: "Follow-up to" the question it came out of, as a link to
 * it, who takes part with their kind in words, and, when nobody closed it and its seven days
 * without activity ran out, that it is closed for that reason. The question's title comes from
 * its own detail; until it has come its place holds a silent line, and a question that cannot be
 * read is still linked as "the question". Any other thread shows nothing here.
 */
export function PrivateThreadLine({
  boardId,
  discussion,
}: {
  boardId: string;
  discussion: Discussion;
}) {
  const parentId = discussion.parent_discussion_id ?? "";
  const parent = useQuery({
    queryKey: keys.discussion(boardId, parentId),
    queryFn: () => api.getDiscussion(boardId, parentId),
    enabled: isPrivate(discussion) && parentId !== "",
  });
  if (!isPrivate(discussion)) return null;
  return (
    <div className="mt-1.5 grid gap-1 text-[13.5px] text-[var(--muted-foreground)]">
      {parentId === "" ? null : (
        <div className="flex flex-wrap items-center gap-x-1.5">
          <span>Follow-up to</span>
          {answered(parent) ? (
            <Link to={boardDiscussionPath(boardId, parentId)} className={LINK}>
              {parent.data?.title ?? "the question"}
            </Link>
          ) : (
            <QuietPlaceholder>
              <SkeletonLine className="w-48" />
            </QuietPlaceholder>
          )}
        </div>
      )}
      <p className="m-0">Taking part: {membersLine(discussion.members)}</p>
      {discussion.closed_by_silence ? <p className="m-0">{CLOSED_BY_SILENCE}</p> : null}
    </div>
  );
}
