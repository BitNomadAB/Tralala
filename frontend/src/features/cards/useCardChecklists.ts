import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/lib/api";
import { keys } from "@/lib/queries";
import type { CardDetail, ChecklistItem } from "@/lib/types";

/** The card with one checklist item ticked or unticked, as the server will answer it. */
export function withItemToggled(card: CardDetail, itemId: string): CardDetail {
  return {
    ...card,
    checklists: (card.checklists ?? []).map((checklist) => ({
      ...checklist,
      items: checklist.items.map((item) =>
        item.id === itemId ? { ...item, completed: !item.completed } : item,
      ),
    })),
  };
}

/**
 * The card's checklist forms and mutations. Called by the dialog, so text typed into a form lives
 * as long as the dialog does. A tick shows at once (the checkbox a person just pressed reads its
 * new state), ticks are saved one at a time in the order made, and the refetch after the last one
 * puts back what the server holds, also after a refusal.
 * A new checklist or item is sent once: its Add is held while it is on its way.
 */
export function useCardChecklists({
  boardId,
  loopId,
  cardId,
  refresh,
  onError,
}: {
  boardId: string;
  loopId: string;
  cardId: string;
  refresh: () => void;
  onError: (error: unknown) => void;
}) {
  const queryClient = useQueryClient();
  const [checklistTitle, setChecklistTitle] = useState("");
  const [itemText, setItemText] = useState<Record<string, string>>({});

  const checklistMutation = useMutation({
    mutationFn: (title: string) => api.addChecklist(boardId, loopId, cardId, title),
    onSuccess: () => {
      setChecklistTitle("");
      refresh();
    },
    onError,
  });

  const itemMutation = useMutation({
    mutationFn: ({ checklistId, text }: { checklistId: string; text: string }) =>
      api.addChecklistItem(boardId, checklistId, text),
    onSuccess: () => {
      setItemText({});
      refresh();
    },
    onError,
  });

  const toggleKey = ["checklist-ticks", boardId, cardId];
  const toggleItemMutation = useMutation({
    mutationKey: toggleKey,
    // One after another, in the order they were made: two quick ticks of one item are two answers,
    // and the server keeps the last one it is sent.
    scope: { id: `checklist-ticks:${boardId}:${cardId}` },
    mutationFn: (item: ChecklistItem) =>
      api.updateChecklistItem(boardId, item.id, { completed: !item.completed }),
    onMutate: async (item: ChecklistItem) => {
      const cardKey = keys.card(boardId, loopId, cardId);
      // A read of the card already on its way left before this tick and would take it away again.
      await queryClient.cancelQueries({ queryKey: cardKey });
      queryClient.setQueryData<CardDetail>(cardKey, (current) =>
        current ? withItemToggled(current, item.id) : current,
      );
    },
    onError,
    // The card is read again once the last tick has been saved: a read between two would show the
    // later one undone until it is.
    onSettled: () => {
      if (queryClient.isMutating({ mutationKey: toggleKey }) <= 1) refresh();
    },
  });

  return {
    checklistTitle,
    setChecklistTitle,
    itemText,
    changeItemText: (checklistId: string, text: string) => {
      setItemText((current) => ({ ...current, [checklistId]: text }));
    },
    addChecklist: (title: string) => {
      if (!checklistMutation.isPending) checklistMutation.mutate(title);
    },
    addingChecklist: checklistMutation.isPending,
    addItem: (checklistId: string, text: string) => {
      if (!itemMutation.isPending) itemMutation.mutate({ checklistId, text });
    },
    /** The checklist an item is being added to, while it is on its way. */
    addingItemTo: itemMutation.isPending ? itemMutation.variables.checklistId : null,
    toggleItem: (item: ChecklistItem) => {
      toggleItemMutation.mutate(item);
    },
  };
}
