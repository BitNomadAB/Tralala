import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { useParams } from "react-router-dom";
import { usePageTitle } from "@/app/usePageTitle";
import { Tab, TabList, TabPanel, Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/useToast";
import { ActivityPanel } from "@/features/activity/ActivityPanel";
import { useAuth } from "@/features/auth/useAuth";
import { TicketModal } from "@/features/cards/TicketModal";
import { answered } from "@/lib/answered";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys, useBoard, useLists, useLoop, useLoopSummaries, useReadiness } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { useLoopTools } from "@/webmcp/useWebMcp";
import { AddColumnForm } from "./AddColumnForm";
import { KanbanFilters } from "./KanbanFilters";
import { LoopHeader } from "./LoopHeader";
import { LoopKanban } from "./LoopKanban";
import { LoopNotesPanel } from "./LoopNotesPanel";
import { LoopNotices } from "./LoopNotices";
import { LoopPagePlaceholder } from "./LoopPagePlaceholder";
import { LoopPlanTab } from "./LoopPlanTab";
import { LoopToolbar } from "./LoopToolbar";
import { PocDecisionsPanel } from "./PocDecisionsPanel";
import { PocNotices } from "./PocNotices";
import { emptyColumnText, NO_FILTERS, useLoopCards, type TicketFilters } from "./useLoopCards";
import { parseTab, TAB_LABELS, useLoopView } from "./useLoopView";
import { useTicketDialog } from "./useTicketDialog";

/**
 * The Loop page: the header with the person's next decision, the notices of POC decisions that wait
 * for a review, then the tabs Kanban, Plan, Notes and Decisions (`?tab=`, the Kanban when absent;
 * Decisions carries the number of open ones). `?card=` opens a Ticket over whichever tab is shown, and
 * `?discussion=` one of its discussions in the same dialog.
 *
 * Keyed on the Loop: the route keeps this page when the search or a link opens another Loop, and
 * a draft (Info, a note, a column's name, the filters) belongs to the Loop it was written in.
 */
export function LoopPage() {
  const { boardId = "", loopId = "" } = useParams();
  return <LoopContent key={`${boardId}/${loopId}`} boardId={boardId} loopId={loopId} />;
}

function LoopContent({ boardId, loopId }: { boardId: string; loopId: string }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const boardQuery = useBoard(boardId);
  const loopQuery = useLoop(boardId, loopId);
  usePageTitle({ page: "loop", loop: loopQuery.data?.name, board: boardQuery.data?.name });
  const listsQuery = useLists(boardId, loopId);
  const summaries = useLoopSummaries(boardId);
  // What the header and the notices above the tabs decide on: asked beside the Loop, waited for
  // with it, so the button, the line and the panels stand with the page and never push the tabs.
  const readiness = useReadiness(boardId, loopId);
  const { actor } = useAuth();
  const view = useLoopView(loopQuery.data?.stage ?? "draft", loopQuery.data?.without_plan);
  // A search result or a discussion deep-links the Ticket it points at.
  const dialog = useTicketDialog();
  const [showActivity, setShowActivity] = useState(false);
  const [addingList, setAddingList] = useState(false);
  const [listName, setListName] = useState("");
  const [filters, setFilters] = useState<TicketFilters>(NO_FILTERS);
  // A tab's content is mounted the first time it is shown and kept, so a run the Plan tab follows
  // or a draft of Info survives a look at the Kanban.
  const [seen, setSeen] = useState<ReadonlySet<string>>(() => new Set([view.tab]));
  if (!seen.has(view.tab)) setSeen(new Set([...seen, view.tab]));

  const lists = useMemo(() => listsQuery.data ?? [], [listsQuery.data]);
  const cards = useLoopCards({
    boardId,
    loopId,
    lists,
    filters,
  });

  const invalidateLists = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: keys.lists(boardId, loopId) });
    void queryClient.invalidateQueries({ queryKey: keys.loop(boardId, loopId) });
  }, [queryClient, boardId, loopId]);

  const invalidateCards = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: keys.loopCardsPrefix(boardId, loopId) });
    void queryClient.invalidateQueries({ queryKey: keys.readiness(boardId, loopId) });
    void queryClient.invalidateQueries({ queryKey: keys.loop(boardId, loopId) });
    void queryClient.invalidateQueries({ queryKey: keys.loopSummaries(boardId) });
    void queryClient.invalidateQueries({ queryKey: keys.waitingLoops });
    void queryClient.invalidateQueries({ queryKey: keys.board(boardId) });
    // A Ticket done can make a POC decision due; a feedback answer is a new Ticket.
    void queryClient.invalidateQueries({ queryKey: keys.pocDecisions(boardId, loopId) });
  }, [queryClient, boardId, loopId]);

  const onLoopChanged = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: keys.loopDocuments(boardId, loopId) });
    void queryClient.invalidateQueries({ queryKey: keys.loopPlan(boardId, loopId) });
    invalidateCards();
  }, [queryClient, boardId, loopId, invalidateCards]);

  const createListMutation = useMutation({
    mutationFn: (name: string) => api.createList(boardId, loopId, name),
    onSuccess: invalidateLists,
    onError: () => {
      toast.push({ title: "Could not create column", variant: "error" });
    },
  });

  useLoopTools({
    boardId,
    loopId,
    loopName: loopQuery.data?.name ?? "",
    lists,
    cardsByList: cards.cardsByList,
    onOpenCard: dialog.openCard,
  });

  if (!answered(boardQuery, loopQuery, summaries, readiness)) {
    return <LoopPagePlaceholder tab={view.tab} />;
  }

  if (boardQuery.error || !boardQuery.data || loopQuery.error || !loopQuery.data) {
    const error = boardQuery.error ?? loopQuery.error;
    return (
      <p role="alert" className="text-sm text-[var(--destructive)]">
        {describeError(error, "Loop unavailable.")}
      </p>
    );
  }

  const board = boardQuery.data;
  const loop = loopQuery.data;
  const readOnly =
    board.status !== "active" ||
    loop.stage === "completed" ||
    loop.stage === "cancelled" ||
    loop.archived_at !== null;
  const kanban = view.tab === "kanban";
  const summary = summaries.data?.loops.find((entry) => entry.id === loop.id);
  const openDecisions = summary?.poc_decisions.open ?? 0;

  return (
    <section
      className={cn(
        "flex min-h-[calc(100vh-7rem)] flex-col gap-3",
        // The Kanban fills the window and scrolls inside its columns, but only in a window tall
        // enough for that; a short one (400% zoom) lets the page grow and scroll (WCAG 1.4.10).
        kanban && "[@media(min-height:36rem)]:h-[calc(100vh-7rem)]",
      )}
    >
      <LoopToolbar board={board} />

      <LoopHeader
        board={board}
        loop={loop}
        summary={summary}
        summaryError={summaries.error}
        view={view}
        readOnly={readOnly}
        columnCount={lists.length}
        onChanged={onLoopChanged}
        onToggleActivity={() => setShowActivity((value) => !value)}
      />

      <LoopNotices board={board} loop={loop} readOnly={readOnly} />
      {readOnly ? null : (
        <PocNotices
          boardId={boardId}
          loopId={loopId}
          counts={summary?.poc_decisions}
          onShow={() => view.show("decisions")}
        />
      )}

      <div className="flex min-h-0 flex-1 flex-col gap-3 lg:flex-row">
        <Tabs
          value={view.tab}
          onChange={(tab) => view.show(parseTab(tab))}
          className="flex min-h-0 min-w-0 flex-1 flex-col"
        >
          <TabList label="Loop views" className="mb-1">
            <Tab value="kanban">{TAB_LABELS.kanban}</Tab>
            <Tab value="plan">{TAB_LABELS.plan}</Tab>
            <Tab value="notes">{TAB_LABELS.notes}</Tab>
            <Tab value="decisions">
              {TAB_LABELS.decisions}
              {openDecisions > 0 ? (
                <>
                  {/* The space keeps the accessible name "Decisions 2", not "Decisions2". */}{" "}
                  <span className="ml-1 rounded-full bg-[var(--surface-raised)] px-1.5 text-xs tabular-nums text-[var(--muted-foreground)]">
                    {openDecisions}
                  </span>
                </>
              ) : null}
            </Tab>
          </TabList>
          <TabPanel value="kanban" className="flex min-h-0 flex-1 flex-col gap-3">
            <KanbanFilters
              filters={filters}
              onFiltersChange={setFilters}
              matchCount={cards.matchCount}
              matchShown={cards.matchShown}
              searchError={cards.searchError}
            />
            <LoopKanban
              boardId={boardId}
              loopId={loopId}
              lists={lists}
              listsPending={!answered(listsQuery)}
              cardsByList={cards.cardsByList}
              totalsByList={cards.totalsByList}
              pendingLists={cards.pendingLists}
              matchingIds={cards.matchingIds}
              filtering={cards.filtering}
              speaks={kanban}
              emptyText={emptyColumnText(cards.matchingIds !== null, cards.matchCount)}
              readOnly={readOnly}
              withoutPlan={loop.without_plan}
              onOpenCard={dialog.openCard}
              onListsChanged={invalidateLists}
              onCardsChanged={invalidateCards}
            >
              <AddColumnForm
                adding={addingList}
                onAddingChange={setAddingList}
                name={listName}
                onNameChange={setListName}
                readOnly={readOnly}
                onCreate={(name) => createListMutation.mutate(name)}
              />
            </LoopKanban>
          </TabPanel>
          <TabPanel value="plan" className="pt-2">
            {seen.has("plan") ? (
              <LoopPlanTab
                boardId={boardId}
                loop={loop}
                doc={view.doc}
                onDocChange={(doc) => view.show("plan", doc)}
                readOnly={readOnly}
                onChanged={onLoopChanged}
              />
            ) : null}
          </TabPanel>
          <TabPanel value="notes" className="pt-2">
            {seen.has("notes") ? (
              <LoopNotesPanel boardId={boardId} loop={loop} readOnly={readOnly} />
            ) : null}
          </TabPanel>
          <TabPanel value="decisions" className="pt-2">
            {seen.has("decisions") ? (
              <PocDecisionsPanel
                boardId={boardId}
                loopId={loopId}
                canAnswer={!readOnly && actor?.type === "user"}
                onChanged={invalidateCards}
              />
            ) : null}
          </TabPanel>
        </Tabs>

        {showActivity ? (
          <ActivityPanel boardId={boardId} onClose={() => setShowActivity(false)} />
        ) : null}
      </div>

      {dialog.open ? (
        <TicketModal
          boardId={boardId}
          loopId={loopId}
          cardId={dialog.cardId}
          discussionId={dialog.discussionId}
          onClose={dialog.close}
          onBackToTicket={dialog.backToTicket}
          ticketHref={cards.ticketHref}
          returnFocus={dialog.returnFocus}
        />
      ) : null}
    </section>
  );
}
