import { useDroppable } from "@dnd-kit/core";
import { SortableContext, verticalListSortingStrategy } from "@dnd-kit/sortable";
import type { MenuItem } from "@/components/ui/menu";
import { QuietPlaceholder, SkeletonLine } from "@/components/ui/placeholder";
import type { Card } from "@/lib/types";
import { cn } from "@/lib/utils";
import type { DragData } from "./dragData";
import { TicketCard } from "./TicketCard";
import type { CardControl } from "./useKanbanMoves";

/**
 * The body of a Kanban column: the place cards are dropped on, its cards in order, and what it
 * says while it has none (`emptyText`). While its cards have not answered (`pending`) two quiet
 * cards stand in their place and nothing says the column is empty; the Kanban's own placeholder
 * said what loads the first time, and a column added later needs no announcement of its own.
 */
export function KanbanColumnCards({
  listId,
  cards,
  pending,
  emptyText,
  withoutPlan,
  cardActions,
  focusCard,
  onCardFocused,
  onOpenCard,
}: {
  listId: string;
  cards: Card[];
  pending: boolean;
  emptyText: string;
  withoutPlan: boolean;
  cardActions: (card: Card) => readonly MenuItem[];
  focusCard: { cardId: string; control: CardControl } | null;
  onCardFocused: () => void;
  onOpenCard: (card: Card) => void;
}) {
  const { setNodeRef, isOver } = useDroppable({
    id: `list-body:${listId}`,
    data: { type: "list-body", listId } satisfies DragData,
  });
  return (
    <div
      ref={setNodeRef}
      className={cn(
        "scrollbar-thin mt-2 flex min-h-[60px] flex-1 flex-col gap-2 overflow-y-auto px-2.5 pb-2",
        isOver && "bg-[color-mix(in_srgb,var(--primary)_8%,transparent)]",
      )}
    >
      {pending ? (
        <QuietPlaceholder className="[&>div]:gap-2">
          <SkeletonLine className="h-16 rounded-lg" />
          <SkeletonLine className="h-16 rounded-lg" />
        </QuietPlaceholder>
      ) : (
        <>
          <SortableContext
            items={cards.map((card) => card.id)}
            strategy={verticalListSortingStrategy}
          >
            <ul className="flex flex-col gap-2">
              {cards.map((card) => (
                <TicketCard
                  key={card.id}
                  card={card}
                  onOpen={onOpenCard}
                  withoutPlan={withoutPlan}
                  actions={cardActions(card)}
                  focus={focusCard?.cardId === card.id ? focusCard.control : null}
                  onFocused={onCardFocused}
                />
              ))}
            </ul>
          </SortableContext>
          {cards.length === 0 ? (
            <p className="px-1 py-3 text-center text-xs text-[var(--foreground-faint)]">
              {emptyText}
            </p>
          ) : null}
        </>
      )}
    </div>
  );
}
