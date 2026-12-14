import { ChevronRight } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { HeldButton } from "@/components/ui/held-button";
import { Section } from "@/components/ui/section";
import { useOptionalAuth } from "@/features/auth/useAuth";
import { BulkCloseLoopsDialog } from "@/features/loops/BulkCloseLoopsDialog";
import { isReadyToQuickClose, toCloseableTarget } from "@/features/loops/fasttrackReady";
import { ReadyToVerifyList } from "@/features/loops/ReadyToVerifyList";
import type { DiscussionInboxRow, WaitingReferenceProposal } from "@/lib/types";
import { cn } from "@/lib/utils";
import type { WaitingRow } from "./boardSummaries";
import { useAnnounceResults } from "./resultAnnouncements";
import { useWaitsCollapsed } from "./waitsCollapsed";
import {
  WaitingDiscussionItem,
  WaitingLoopItem,
  WaitingReferenceItem,
  WaitsPlaceholder,
} from "./WaitsForYouRows";
import { pageItems, pageWindow, rangeText, type PageWindow } from "./waitsPaging";

/** One row of the section: a Loop's decision, a board's reference proposal, or a discussion. */
type WaitsItem =
  | { kind: "loop"; row: WaitingRow }
  | { kind: "reference"; row: WaitingReferenceProposal }
  | { kind: "discussion"; row: DiscussionInboxRow };

/**
 * About five rows and the top of a sixth, so it shows there is more: the list scrolls inside this
 * height. With more than one page the list keeps it on every page, so the controls under it stay put.
 */
const CAPPED_HEIGHT = "max-h-[27rem]";
const FULL_HEIGHT = "h-[27rem]";

/**
 * What waits for the person, first: one row per Loop, across their boards, whose next step is a
 * decision only a person makes. Each row names the board and the Loop (marked "Without a plan" when
 * it runs without one), says what it waits for and offers the link that opens the Loop page where
 * the decision is made; a Loop whose POC decisions wait for a review, or that misses something from a
 * person, has a row of its own leading to its Decisions tab. After the Loops come the boards whose
 * reference material has a proposal waiting, each leading to the board's reference material page,
 * and then the discussions that wait for the person's decision,
 * each opening the discussion on its Ticket or on its board. While `pending` (a board, the inbox or
 * a board's Loops have not answered) the list is drawn as rows in its usual size and the count and
 * the line about boards that could not be read wait too, so the list does not grow row by row and
 * push the boards down; then it shows all at once.
 *
 * The list scrolls inside a capped height and is paged ten rows at a time. The heading's button
 * collapses the section, and this browser remembers it, so the boards are near the top for a person
 * who only wants to reach them; the count stays in the heading.
 */
export function WaitsForYou({
  rows,
  proposals = [],
  discussions,
  pending,
  failed,
}: {
  rows: readonly WaitingRow[];
  /** Boards whose reference material has a proposal waiting for the person. */
  proposals?: readonly WaitingReferenceProposal[] | undefined;
  /** Inbox rows that wait for the person's decision. */
  discussions: readonly DiscussionInboxRow[];
  pending: boolean;
  failed: number;
}) {
  const bodyId = useId();
  const [collapsed, toggle] = useWaitsCollapsed();
  const auth = useOptionalAuth();
  const isHuman = auth?.actor?.type === "user";
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [bulkTargets, setBulkTargets] = useState<
    readonly ReturnType<typeof toCloseableTarget>[] | null
  >(null);

  const readyByKey = useMemo(() => {
    const map = new Map<string, ReturnType<typeof toCloseableTarget>>();
    for (const row of rows) {
      if (row.kind === "next" && isReadyToQuickClose(row.loop, row.board.workflow_mode)) {
        map.set(`${row.board.id}/${row.loop.id}`, toCloseableTarget(row.board, row.loop));
      }
    }
    return map;
  }, [rows]);
  const readyTargets = [...readyByKey.values()];
  const selectedTargets = [...selected]
    .map((key) => readyByKey.get(key))
    .filter((item): item is NonNullable<typeof item> => item !== undefined);

  const toggleSelect = (key: string) => {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const items: WaitsItem[] = [
    ...rows.map((row) => ({ kind: "loop" as const, row })),
    ...proposals.map((row) => ({ kind: "reference" as const, row })),
    ...discussions.map((row) => ({ kind: "discussion" as const, row })),
  ];
  const count = items.length;
  const title = (
    <button
      type="button"
      aria-expanded={!collapsed}
      aria-controls={bodyId}
      onClick={toggle}
      className="inline-flex items-center gap-1.5 rounded-sm hover:text-[var(--primary)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)]"
    >
      <ChevronRight
        size={15}
        aria-hidden="true"
        className={cn(
          "shrink-0 text-[var(--foreground-faint)] transition-transform duration-150 motion-reduce:transition-none",
          !collapsed && "rotate-90",
        )}
      />
      Waits for you
    </button>
  );
  return (
    <Section title={title} count={!pending && count > 0 ? count : undefined} size="lg" level={2}>
      <div id={bodyId} hidden={collapsed}>
        {pending ? (
          <WaitsPlaceholder />
        ) : count === 0 ? (
          <EmptyState message="Nothing waits for you." className="card-surface px-4 py-3.5" />
        ) : (
          <div className="flex flex-col gap-4">
            {isHuman && selectedTargets.length > 0 ? (
              <div className="flex items-center justify-between gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface-2)] px-3 py-2 text-sm">
                <span>
                  {selectedTargets.length} {selectedTargets.length === 1 ? "Loop" : "Loops"}{" "}
                  selected
                </span>
                <Button type="button" size="sm" onClick={() => setBulkTargets(selectedTargets)}>
                  Close selected ({selectedTargets.length})
                </Button>
              </div>
            ) : null}
            <PagedList
              items={items}
              isHuman={isHuman}
              readyKeys={readyByKey}
              selected={selected}
              onToggleSelect={toggleSelect}
            />
          </div>
        )}
        <div className={count > 0 ? "mt-4" : ""}>
          <ReadyToVerifyList
            targets={readyTargets}
            isHuman={isHuman}
            showBoard
            level={3}
            onChanged={() => setSelected(new Set())}
          />
        </div>
        {!pending && failed > 0 ? (
          <p className="mt-2 text-xs text-[var(--foreground-faint)]">
            {failed === 1 ? "1 board" : `${failed} boards`} could not be read; their Loops are not
            listed.
          </p>
        ) : null}
      </div>
      {bulkTargets !== null ? (
        <BulkCloseLoopsDialog
          open
          targets={bulkTargets}
          onClose={() => setBulkTargets(null)}
          onCompleted={() => setSelected(new Set())}
        />
      ) : null}
    </Section>
  );
}

/**
 * The rows of one page in a list that scrolls inside its capped height, with the range and
 * Previous and Next under it when there is more than one page. The list needs no tab stop of its
 * own to be scrolled by a keyboard: every row holds a link, and the browser scrolls the row whose
 * link takes the focus into view.
 */
function PagedList({
  items,
  isHuman,
  readyKeys,
  selected,
  onToggleSelect,
}: {
  items: readonly WaitsItem[];
  isHuman: boolean;
  readyKeys: ReadonlyMap<string, unknown>;
  selected: ReadonlySet<string>;
  onToggleSelect: (key: string) => void;
}) {
  const [page, setPage] = useState(0);
  const shown = pageWindow(page, items.length);
  // The list shrank below the page shown: the last page stands in for it from now on.
  if (shown.page !== page) setPage(shown.page);
  const paged = shown.pages > 1;
  const range = rangeText(shown, items.length);
  useAnnounceResults(String(shown.page), true, `Showing ${range}.`);
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    if (list.current) list.current.scrollTop = 0;
  }, [shown.page]);

  return (
    <>
      <ul
        ref={list}
        aria-label="Waits for you"
        className={cn(
          "card-surface scrollbar-thin divide-y divide-[var(--border-soft)] overflow-y-auto",
          paged ? FULL_HEIGHT : CAPPED_HEIGHT,
        )}
      >
        {pageItems(items, shown).map((item) => {
          if (item.kind === "reference") {
            return (
              <WaitingReferenceItem key={`reference/${item.row.board_id}`} proposal={item.row} />
            );
          }
          if (item.kind === "discussion") {
            return (
              <WaitingDiscussionItem
                key={`${item.row.board_id}/${item.row.discussion_id}`}
                discussion={item.row}
              />
            );
          }
          const key = `${item.row.board.id}/${item.row.loop.id}`;
          const selectable = isHuman && item.row.kind === "next" && readyKeys.has(key);
          return (
            <WaitingLoopItem
              key={`${item.row.loop.id}/${item.row.kind}`}
              row={item.row}
              selectable={selectable}
              selected={selected.has(key)}
              onToggleSelect={() => onToggleSelect(key)}
            />
          );
        })}
      </ul>
      {paged ? <Pager shown={shown} range={range} onPage={setPage} /> : null}
    </>
  );
}

/**
 * Which rows are shown, and Previous and Next. On the first and the last page the button that
 * leads nowhere stays where it is, unavailable (`aria-disabled`), so it keeps the focus.
 */
function Pager({
  shown,
  range,
  onPage,
}: {
  shown: PageWindow;
  range: string;
  onPage: (page: number) => void;
}) {
  return (
    <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
      <p className="m-0 text-xs tabular-nums text-[var(--foreground-faint)]">{range}</p>
      <div className="flex gap-1.5">
        <HeldButton
          size="sm"
          variant="secondary"
          held={shown.page === 0}
          onClick={() => onPage(shown.page - 1)}
        >
          Previous
        </HeldButton>
        <HeldButton
          size="sm"
          variant="secondary"
          held={shown.page === shown.pages - 1}
          onClick={() => onPage(shown.page + 1)}
        >
          Next
        </HeldButton>
      </div>
    </div>
  );
}
