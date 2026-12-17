import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  PointerSensor,
  closestCorners,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import { sortableKeyboardCoordinates } from "@dnd-kit/sortable";
import { useMutation } from "@tanstack/react-query";
import { useMemo, useState, type ReactNode } from "react";
import { Placeholder, QuietPlaceholder, SkeletonColumns } from "@/components/ui/placeholder";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { shownOf } from "@/lib/shownOf";
import type { BoardList, Card } from "@/lib/types";
import { dragData } from "./dragData";
import { KANBAN_INSTRUCTIONS, kanbanAnnouncements } from "./kanbanAnnouncements";
import { KanbanColumn } from "./KanbanColumn";
import { cardMoveItems, columnMoveItems, currentTarget, dropTarget, findCard } from "./kanbanMoves";
import { reviewColumnItem, useReviewColumn } from "./reviewColumn";
import { TicketCard } from "./TicketCard";
import { useKanbanMoves } from "./useKanbanMoves";

/** No column waits for its cards. */
const NONE_PENDING: ReadonlySet<string> = new Set();
const NO_TOTALS: Readonly<Record<string, number>> = {};

/**
 * The Loop's columns with drag and drop: a card moves between columns optimistically, a column moves
 * by position. The same moves are in the card's and the column's menus, for a single pointer or a
 * keyboard without dragging (WCAG 2.5.7). Archiving a column offers Undo (`useKanbanMoves`).
 * `children` is the slot after the last column ("Add column"). In a Loop without a plan
 * (`withoutPlan`) the cards carry no Unplanned mark: the Loop itself is marked.
 *
 * Until the columns (`listsPending`) and every column's cards (`pendingLists`) have answered the
 * first time, one Placeholder draws the columns and says once what loads (quietly while another tab
 * is shown, `speaks` false, whose own placeholder speaks). After that a column whose
 * cards are on their way again (a column just added) draws quiet cards and no count, and while a new
 * filter is answered (`filtering`) the columns keep what they show and say they are busy.
 */
export function LoopKanban({
  boardId,
  loopId,
  lists,
  listsPending = false,
  cardsByList,
  totalsByList = NO_TOTALS,
  pendingLists = NONE_PENDING,
  matchingIds,
  filtering = false,
  speaks = true,
  emptyText = "Drop cards here",
  readOnly,
  withoutPlan = false,
  onOpenCard,
  onListsChanged,
  onCardsChanged,
  children,
}: {
  boardId: string;
  loopId: string;
  lists: BoardList[];
  /** The columns have not answered yet. */
  listsPending?: boolean | undefined;
  cardsByList: Record<string, Card[]>;
  /** How many cards each column holds as the server counts them; more than it sent when cut. */
  totalsByList?: Readonly<Record<string, number>> | undefined;
  /** The columns whose cards have not answered yet. */
  pendingLists?: ReadonlySet<string> | undefined;
  matchingIds: ReadonlySet<string> | null;
  /** A new filter's answer is on its way; the columns show the one before. */
  filtering?: boolean | undefined;
  /** The Kanban is the view on screen, so its placeholder says what loads. */
  speaks?: boolean | undefined;
  /** What a column without cards says (that no Ticket matches, while the filters are set). */
  emptyText?: string;
  readOnly: boolean;
  /** The Loop runs without a plan (`Loop.without_plan`). */
  withoutPlan?: boolean | undefined;
  onOpenCard: (cardId: string) => void;
  onListsChanged: () => void;
  onCardsChanged: () => void;
  children: ReactNode;
}) {
  const toast = useToast();
  const [activeCard, setActiveCard] = useState<Card | null>(null);
  // Drawn once every column and its cards have answered; a later read does not undraw it.
  const [drawn, setDrawn] = useState(false);
  if (!drawn && !listsPending && pendingLists.size === 0) setDrawn(true);

  const createCardMutation = useMutation({
    mutationFn: ({ listId, title, key }: { listId: string; title: string; key: string }) =>
      api.createCard(boardId, loopId, { card: { list_id: listId, title }, idempotencyKey: key }),
    onSuccess: onCardsChanged,
    onError: (error) => {
      toast.push({
        title: "Could not create ticket",
        description: describeError(error, undefined),
        variant: "error",
      });
    },
  });

  const renameListMutation = useMutation({
    mutationFn: ({ listId, name }: { listId: string; name: string }) =>
      api.renameList({ boardId, loopId, listId }, name),
    onSuccess: onListsChanged,
    // The column shows the stored name again, so say why the new one did not stay.
    onError: (error) => {
      onListsChanged();
      toast.push({
        title: "Could not rename column",
        description: describeError(error, undefined),
        variant: "error",
      });
    },
  });

  const setReview = useReviewColumn(boardId, loopId, onListsChanged);

  const moves = useKanbanMoves({
    boardId,
    loopId,
    lists,
    cardsByList,
    filtered: matchingIds !== null,
    onListsChanged,
    onCardsChanged,
  });
  const state = { lists, cardsByList };

  // What a screen reader hears during a drag names the Ticket or the column and where it is.
  const accessibility = useMemo(
    () => ({
      announcements: kanbanAnnouncements({ lists, cardsByList }),
      screenReaderInstructions: KANBAN_INSTRUCTIONS,
    }),
    [lists, cardsByList],
  );

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  function handleDragStart(event: DragStartEvent) {
    const data = dragData(event.active.data.current);
    if (data?.type === "card") setActiveCard(findCard(state, data.cardId) ?? null);
  }

  function handleDragEnd(event: DragEndEvent) {
    setActiveCard(null);
    const activeData = dragData(event.active.data.current);
    const over = event.over;
    if (!over) return;
    const overData = dragData(over.data.current);

    if (activeData?.type === "list") {
      const fromIndex = lists.findIndex((list) => list.id === activeData.listId);
      const overId = overData?.listId ?? over.id;
      const toIndex = lists.findIndex((list) => list.id === overId);
      if (fromIndex < 0 || toIndex < 0 || fromIndex === toIndex) return;
      // dnd-kit says where it landed; a keyboard keeps the focus on the column's grip.
      const byKeyboard = event.activatorEvent instanceof KeyboardEvent;
      moves.moveColumn(activeData.listId, toIndex, byKeyboard ? { focus: "grip" } : {});
      return;
    }

    if (activeData?.type !== "card") return;
    const card = findCard(state, activeData.cardId);
    const target = card ? dropTarget(state, card, overData) : null;
    if (!card || !target) return;
    // Dropped where it was: nothing to store.
    const here = currentTarget(state, card);
    if (target.listId === here.listId && target.index === here.index) return;
    // dnd-kit says where it landed; a keyboard keeps the focus on the grip of the moved card.
    const byKeyboard = event.activatorEvent instanceof KeyboardEvent;
    moves.moveCard(card, target, byKeyboard ? { focus: "grip" } : {});
  }

  if (!drawn) {
    const columns = <SkeletonColumns count={Math.max(lists.length, 3)} />;
    return speaks ? (
      <Placeholder what="the Kanban" className="min-h-56 flex-1">
        {columns}
      </Placeholder>
    ) : (
      <QuietPlaceholder className="min-h-56 flex-1">{columns}</QuietPlaceholder>
    );
  }

  return (
    // Never squeezed to a sliver when the page around it is short.
    <div className="flex min-h-56 flex-1 gap-4">
      <DndContext
        sensors={sensors}
        accessibility={accessibility}
        collisionDetection={closestCorners}
        onDragStart={handleDragStart}
        onDragEnd={handleDragEnd}
        onDragCancel={() => setActiveCard(null)}
      >
        <div
          className="scrollbar-thin flex min-h-0 flex-1 items-start gap-3 overflow-x-auto pb-2"
          role="region"
          aria-label="Loop Kanban columns"
          aria-busy={filtering || undefined}
        >
          {lists.map((list: BoardList) => {
            const allCards = cardsByList[list.id] ?? [];
            const cards = matchingIds
              ? allCards.filter((card) => matchingIds.has(card.id))
              : allCards;
            const focusCard = moves.cardFocus?.listId === list.id ? moves.cardFocus : null;
            // A filter counts what it shows; otherwise the column says how many it holds.
            const total = totalsByList[list.id] ?? allCards.length;
            return (
              <div key={list.id} className="h-full">
                <KanbanColumn
                  list={list}
                  cards={cards}
                  count={matchingIds ? cards.length : total}
                  cut={matchingIds ? null : shownOf(allCards.length, total, "Tickets")}
                  pending={pendingLists.has(list.id)}
                  emptyText={emptyText}
                  readOnly={readOnly}
                  withoutPlan={withoutPlan}
                  reviewItem={reviewColumnItem(list, readOnly, (isReview) =>
                    setReview(list, isReview),
                  )}
                  moveItems={columnMoveItems(lists, list.id, readOnly, (to) => {
                    moves.moveColumn(list.id, to, { announce: true, focus: "menu" });
                  })}
                  cardActions={(card) =>
                    cardMoveItems(
                      state,
                      card,
                      readOnly,
                      (target) => {
                        moves.moveCard(card, target, { announce: true, focus: "actions" });
                      },
                      matchingIds !== null,
                    )
                  }
                  focusCard={focusCard}
                  onCardFocused={moves.cardFocused}
                  focus={moves.columnFocus?.listId === list.id ? moves.columnFocus.control : null}
                  onFocused={moves.columnFocused}
                  onOpenCard={(card) => onOpenCard(card.id)}
                  onCreateCard={async (title, key) => {
                    await createCardMutation.mutateAsync({ listId: list.id, title, key });
                  }}
                  onRename={(name) => renameListMutation.mutate({ listId: list.id, name })}
                  onArchive={() => moves.archiveColumn(list)}
                />
              </div>
            );
          })}

          {children}
        </div>
        <DragOverlay dropAnimation={null}>
          {activeCard ? <TicketCard card={activeCard} overlay withoutPlan={withoutPlan} /> : null}
        </DragOverlay>
      </DndContext>
    </div>
  );
}
