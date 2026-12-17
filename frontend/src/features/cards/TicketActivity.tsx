import { useState } from "react";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Section } from "@/components/ui/section";
import { Segmented } from "@/components/ui/segmented";
import { Tab, TabList, TabPanel, Tabs } from "@/components/ui/tabs";
import { renderMarkdown, type MarkdownOptions } from "@/lib/markdown";
import type { ActivityEntry, CardDetail } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";
import { CardComments } from "./CardComments";
import { CardHistory } from "./CardHistory";
import { TicketDiscussions } from "./TicketDiscussions";
import { completionComments } from "./ticketText";
import type { useCardComments } from "./useCardComments";
import type { TicketDiscussions as TicketDiscussionsState } from "./useTicketDiscussions";

/**
 * "Work": what a coding session recorded on the Ticket: the summary it wrote, the completion
 * (and a person's confirmation of a human-only one), and each completion comment with its
 * evidence. Says so when nothing is recorded yet.
 */
const WORK_VIEWS = [
  { value: "you", label: "For you" },
  { value: "ai", label: "For AI" },
] as const;

function TicketWork({
  card,
  level,
  ticketHref,
}: {
  card: CardDetail;
  /** The level of a heading in a completion comment. */
  level: 3 | 4;
  ticketHref?: MarkdownOptions["ticketHref"];
}) {
  const [viewMode, setViewMode] = useState<"you" | "ai">("you");
  const summary = card.summary_source === "agent" && card.summary ? card.summary : null;
  const completions = completionComments(card.comments ?? []);
  const hasDual = completions.some((comment) => Boolean(comment.human_content));
  if (summary === null && card.completed_at === null && completions.length === 0) {
    return (
      <EmptyState message="No work recorded yet. A coding session's summaries and the completion with its evidence appear here." />
    );
  }
  return (
    <div className="grid gap-3">
      {hasDual ? (
        <div className="flex justify-end">
          <Segmented
            label="Work view"
            value={viewMode}
            options={WORK_VIEWS}
            onChange={setViewMode}
          />
        </div>
      ) : null}
      <ul aria-label="Work" className="m-0 grid list-none grid-cols-1 gap-3 p-0 text-sm">
        {summary ? (
          <li className="grid grid-cols-1 gap-1">
            <span className="text-xs text-[var(--foreground-faint)]">
              A coding session wrote the summary
            </span>
            <p className="m-0">{summary}</p>
            {card.summary_stale ? (
              <p className="m-0 text-xs text-[var(--warning)]">
                The Ticket changed after this summary was written; it may be out of date.
              </p>
            ) : null}
          </li>
        ) : null}
        {card.completed_at ? (
          <li>
            <b className="font-semibold">Completed</b>
            <span className="text-[var(--muted-foreground)]">
              {" "}
              · {formatDateTime(card.completed_at)}
            </span>
            {card.human_confirmed_at ? (
              <div className="text-xs text-[var(--foreground-faint)]">
                A person confirmed the human action · {formatDateTime(card.human_confirmed_at)}
              </div>
            ) : null}
          </li>
        ) : null}
        {completions.map((comment) => {
          const shown =
            viewMode === "ai" ? comment.content : (comment.human_content ?? comment.content);
          return (
            <li
              key={comment.id}
              className="grid grid-cols-1 gap-1 rounded-lg border border-[var(--border)] p-3"
            >
              <span className="text-xs text-[var(--foreground-faint)]">
                {comment.actor_name ?? "Unknown"} · {formatDateTime(comment.created_at)}
              </span>
              <div className="text-sm">
                {renderMarkdown(shown, { ticketHref, headingLevel: level })}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export type ActivityTab = "comments" | "discussions" | "history" | "work";

const TABS: readonly ActivityTab[] = ["comments", "discussions", "history", "work"];

/**
 * "Activity": the Ticket's comments (live, with the composer), its discussions with their count,
 * its history as event rows, and the work a coding session recorded, as tabs; "Ask the agents"
 * in the header (`onAsk`, absent on a read-only Ticket). The composer stays mounted while another
 * tab shows, so the head's Comment can focus it once the Comments tab is back.
 */
export function TicketActivity({
  level = 3,
  card,
  live,
  comments,
  history,
  historyError,
  nameOf,
  discussions,
  discussionHref,
  onAsk,
  tab,
  onTabChange,
  ticketHref,
}: {
  /** The heading level of "Activity": 2 under the page's h1, 3 under the dialog's h2. */
  level?: 2 | 3 | undefined;
  card: CardDetail;
  live: boolean;
  comments: ReturnType<typeof useCardComments>;
  /** Undefined until the history has answered. */
  history: readonly ActivityEntry[] | undefined;
  historyError: unknown;
  nameOf: (actorId: string) => string | null;
  discussions: TicketDiscussionsState;
  /** Where a discussion's row leads: the Ticket's dialog or the discussion's page. */
  discussionHref: (discussionId: string) => string;
  onAsk: (() => void) | undefined;
  /** The tab shown; the view owns it, so its Comment action can switch back to Comments. */
  tab?: ActivityTab | undefined;
  onTabChange?: ((tab: ActivityTab) => void) | undefined;
  ticketHref?: MarkdownOptions["ticketHref"];
}) {
  const [own, setOwn] = useState<ActivityTab>("comments");
  const shown = tab ?? own;
  const change = (next: string) => {
    const value = TABS.find((name) => name === next) ?? "comments";
    setOwn(value);
    onTabChange?.(value);
  };
  return (
    <Section
      title="Activity"
      level={level}
      trailing={
        onAsk ? (
          <Button variant="secondary" size="sm" onClick={onAsk}>
            Ask the agents
          </Button>
        ) : null
      }
    >
      <Tabs value={shown} onChange={change}>
        <TabList label="Activity">
          <Tab value="comments">Comments</Tab>
          <Tab value="discussions">
            Discussions
            {/* The space keeps the accessible name "Discussions 2". The count's place is held
                while it is not known, so the tabs after it stay where they are. */}{" "}
            <span className="ml-1 inline-block min-w-[2ch] tabular-nums text-[var(--foreground-faint)]">
              {discussions.count}
            </span>
          </Tab>
          <Tab value="history">History</Tab>
          <Tab value="work">Work</Tab>
        </TabList>
        <TabPanel value="comments">
          <CardComments
            live={live}
            mentions={comments.mentions}
            retrying={comments.retryMention.isPending}
            onRetryMention={(jobId) => comments.retryMention.mutate(jobId)}
            comments={card.comments ?? []}
            comment={comments.comment}
            onCommentChange={comments.changeComment}
            onCloseSuggestions={comments.closeSuggestions}
            suggestions={comments.suggestions}
            mentionIndex={comments.mentionIndex}
            onMentionIndexChange={comments.setMentionIndex}
            onChooseAgent={comments.chooseAgent}
            commentField={comments.commentField}
            onSubmitComment={comments.submitComment}
            sending={comments.sending}
            canComment={card.can_comment}
          />
        </TabPanel>
        <TabPanel value="discussions">
          <TicketDiscussions
            discussions={discussions}
            hrefFor={discussionHref}
            onAsk={onAsk}
            shown={shown === "discussions"}
          />
        </TabPanel>
        <TabPanel value="history">
          <CardHistory
            entries={history}
            error={historyError}
            shown={shown === "history"}
            nameOf={nameOf}
          />
        </TabPanel>
        <TabPanel value="work">
          <TicketWork card={card} level={level === 2 ? 3 : 4} ticketHref={ticketHref} />
        </TabPanel>
      </Tabs>
    </Section>
  );
}
