import type { MarkTone } from "@/components/ui/chip";
import type { Discussion, ParticipantKind } from "@/lib/types";
import { isPrivate } from "./privateThreadRules";

/**
 * The words of one row in every list of discussions (`DiscussionRows`): the inbox, Global threads
 * and a board's list, a Ticket's Discussions tab and a question's private threads. A row shows
 * the title, the thread's id, who opened it, when, and how many replies it has; the thread's own
 * view holds the rest (the agents, the sides, the rounds).
 */

/** The most characters a thread's title has (the server's rule) and a row shows. */
export const TITLE_MAX = 80;

/** The characters of a thread's id a row shows; the copy button copies the whole id. */
export const SHORT_ID_LENGTH = 8;

/** What the dialogs that take a title say under the field. */
export const TITLE_HINT = "A few plain words for people, on one line: no file names, code or ids.";

/** One discussion as a row shows it. */
export interface DiscussionRowItem {
  /** The row's key, unique in its list (the inbox lists several boards). */
  id: string;
  /** The thread's id, shown short and copied whole. */
  threadId: string;
  /** The verdict, or the state while the agents talk, as a word with its mark. */
  mark: { word: string; tone: MarkTone };
  /** The thread's title as stored; the row cuts a longer one (`shortTitle`). */
  title: string;
  /** The text on the right: when, or the decision and who took it. */
  aside: string;
  openedBy: { name: string; kind: ParticipantKind };
  /** When the thread was opened (ISO 8601). */
  openedAt: string;
  /** Messages anyone but the opener wrote. */
  replies: number;
  /** In the inbox: where the thread belongs (Ticket key, Loop, board). */
  where?: string | undefined;
  /** Something in it is new for the reader since they last opened it. */
  unread?: boolean | undefined;
  /** A private thread: the mark Private follows the state. */
  private?: boolean | undefined;
}

/** Text on one line, at most `TITLE_MAX` characters; a longer one is cut with an ellipsis. */
export function shortTitle(text: string): string {
  const flat = text.replace(/\s+/g, " ").trim();
  return flat.length <= TITLE_MAX ? flat : `${flat.slice(0, TITLE_MAX - 1).trimEnd()}…`;
}

/** The first characters of a thread's id, as a row shows it. */
export function shortId(id: string): string {
  return id.slice(0, SHORT_ID_LENGTH);
}

/** The copy button's name: "Copy thread id 31854fda". */
export function copyIdLabel(id: string): string {
  return `Copy thread id ${shortId(id)}`;
}

/** "Opened by Ada (person)", "Opened by codex-desktop (key)". */
export function openedByText(opener: DiscussionRowItem["openedBy"]): string {
  return `Opened by ${opener.name} (${opener.kind})`;
}

/** "No replies", "1 reply", "4 replies". */
export function repliesText(count: number): string {
  if (count === 0) return "No replies";
  return count === 1 ? "1 reply" : `${String(count)} replies`;
}

/** What every list built on a thread shows of it, besides its mark and the text on the right. */
export function threadRowParts(
  discussion: Discussion,
): Omit<DiscussionRowItem, "mark" | "aside" | "where"> {
  return {
    id: discussion.id,
    threadId: discussion.id,
    title: discussion.title,
    openedBy: { name: discussion.created_by_name, kind: discussion.created_by_type },
    openedAt: discussion.created_at,
    replies: discussion.reply_count,
    unread: discussion.unread,
    private: isPrivate(discussion),
  };
}
