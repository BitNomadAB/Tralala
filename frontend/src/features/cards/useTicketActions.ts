import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useAnnounce } from "@/components/ui/useAnnounce";
import { useToast } from "@/components/ui/useToast";
import { ApiError, api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import type { BoardList, Card, CardDetail, Workplace } from "@/lib/types";
import { focusRestoredCard } from "./archiveFocus";
import { startWorkTarget } from "./ticketRules";

/** What the toast says when the version the view sent is no longer the Ticket's. */
export const CONFLICT_TEXT = "Someone changed this Ticket. Reload to see it.";

/** A card change as `PATCH` takes it, the version left to the hook. */
export type TicketChange = Omit<Parameters<typeof api.updateCard>[3], "version">;

/** Where a moved card goes in its new column: the end, as the Kanban's drop does. */
const AT_THE_END = 10_000;

/**
 * Every change the Ticket's head and rail make: a field through `PATCH` with the version, a move,
 * Start work (assign the signed-in person when nobody owns it, then move to the next column),
 * completion, a person's confirmation, the workplace and archiving. Each answer is written into
 * the card's query at once, so the next change carries the new version, before `refresh` refetches
 * the rest. A refusal is a toast; a `409 version_conflict` says to reload, and the refetch puts
 * the field back to what the server holds. A decision that went through is announced ("Work
 * started", "Ticket completed"), so a screen reader hears it wherever the focus goes next.
 * Archiving runs at once and closes the view; its toast offers Undo, which restores the Ticket
 * (the view is gone by then, so Undo needs nothing of it but the ids).
 */
export function useTicketActions({
  boardId,
  loopId,
  card,
  lists,
  actorId,
  refresh,
  onArchived,
}: {
  boardId: string;
  loopId: string;
  card: Card;
  lists: readonly BoardList[];
  /** The signed-in person, whom Start work assigns. */
  actorId: string | null;
  refresh: () => void;
  onArchived: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const announce = useAnnounce();

  const mutation = useMutation({
    mutationFn: (run: () => Promise<Card>) => run(),
    onSuccess: (updated: Card) => {
      queryClient.setQueryData<CardDetail>(keys.card(boardId, loopId, card.id), (current) =>
        current ? { ...current, ...updated } : current,
      );
      void queryClient.invalidateQueries({ queryKey: keys.readiness(boardId, loopId) });
      void queryClient.invalidateQueries({ queryKey: keys.lists(boardId, loopId) });
      void queryClient.invalidateQueries({ queryKey: keys.loop(boardId, loopId) });
      // Completing or confirming one Ticket changes what the others wait for: each Ticket view of
      // the Loop read before is read again when it is opened next.
      void queryClient.invalidateQueries({ queryKey: keys.loopCardViews(boardId, loopId) });
      refresh();
    },
    onError: (error: unknown) => {
      if (error instanceof ApiError && error.code === "version_conflict") {
        toast.push({ title: CONFLICT_TEXT, variant: "error" });
      } else {
        toast.push({
          title: "Change rejected",
          description: describeError(error, undefined),
          variant: "error",
        });
      }
      refresh();
    },
  });

  /** Runs one change; resolves true once the server took it, after announcing `done` if given. */
  async function run(change: () => Promise<Card>, done?: string): Promise<boolean> {
    try {
      await mutation.mutateAsync(change);
      if (done) announce(done);
      return true;
    } catch {
      return false;
    }
  }

  const cardId = card.id;

  /** Undo of an archive: restores the Ticket and refetches the board it comes back to. */
  function restore() {
    api.restoreCard(boardId, loopId, cardId).then(
      async () => {
        toast.push({ title: "Ticket restored", variant: "success" });
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: keys.loopCardsPrefix(boardId, loopId) }),
          queryClient.invalidateQueries({ queryKey: keys.lists(boardId, loopId) }),
          queryClient.invalidateQueries({ queryKey: keys.readiness(boardId, loopId) }),
          queryClient.invalidateQueries({ queryKey: keys.card(boardId, loopId, cardId) }),
        ]);
        focusRestoredCard(cardId);
      },
      (error: unknown) => {
        toast.push({
          title: "Could not restore the Ticket",
          description: describeError(error, undefined),
          variant: "error",
        });
      },
    );
  }

  const archive = useMutation({
    mutationFn: () => api.archiveCard(boardId, loopId, card.id),
    onSuccess: () => {
      refresh();
      onArchived();
      toast.push({
        title: "Ticket archived",
        variant: "success",
        action: { label: "Undo", onClick: restore },
      });
    },
    onError: (error: unknown) => {
      toast.push({
        title: "Change rejected",
        description: describeError(error, undefined),
        variant: "error",
      });
    },
  });

  const update = (change: TicketChange) =>
    run(() => api.updateCard(boardId, loopId, card.id, { version: card.version, ...change }));

  const move = (listId: string) =>
    run(
      () =>
        api.moveCard(boardId, loopId, card.id, {
          version: card.version,
          list_id: listId,
          position: AT_THE_END,
        }),
      `Moved to ${lists.find((list) => list.id === listId)?.name ?? "another column"}`,
    );

  const target = startWorkTarget(card, lists);

  const startWork = () =>
    run(async () => {
      let current = card;
      if (current.assignee_actor_id === null && actorId !== null) {
        current = await api.updateCard(boardId, loopId, card.id, {
          version: current.version,
          assignee_actor_id: actorId,
        });
      }
      if (!target) return current;
      return api.moveCard(boardId, loopId, card.id, {
        version: current.version,
        list_id: target.id,
        position: AT_THE_END,
      });
    }, "Work started");

  return {
    pending: mutation.isPending || archive.isPending,
    /** The column Start work moves to; null when Start work is not the decision. */
    startTarget: target,
    update,
    move,
    startWork,
    setCompleted: (completed: boolean) =>
      run(
        () => api.updateCard(boardId, loopId, card.id, { version: card.version, completed }),
        completed ? "Ticket completed" : "Ticket marked incomplete",
      ),
    /** A human-only Ticket is completed by a person's confirmation. */
    confirm: (note: string) =>
      run(
        () => api.confirmHumanTicket(boardId, loopId, card.id, { version: card.version, note }),
        "Human action confirmed",
      ),
    assign: (actorIdOrNobody: string | null) =>
      actorIdOrNobody === null
        ? update({ clear_assignee: true })
        : update({ assignee_actor_id: actorIdOrNobody }),
    setWorkplace: (workplace: Workplace) =>
      run(() => api.setWorkplace(boardId, loopId, card.id, { version: card.version, workplace })),
    archive: () => {
      archive.mutate();
    },
  };
}

export type TicketActions = ReturnType<typeof useTicketActions>;
