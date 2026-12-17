import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useAnnounce } from "@/components/ui/useAnnounce";
import { ApiError, api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import type { Card, CardDetail } from "@/lib/types";
import { CONFLICT_TEXT } from "./useTicketActions";

/** The refusals that are about the reason itself; the dialog shows them under the field. */
const REASON_CODES: ReadonlySet<string> = new Set([
  "return_reason_required",
  "return_reason_too_long",
]);

/** What a refused return says, and whether it is about the reason the person wrote. */
export interface ReturnRefusal {
  message: string;
  aboutReason: boolean;
}

function refusalOf(error: unknown): ReturnRefusal {
  if (error instanceof ApiError && error.code === "version_conflict") {
    return { message: CONFLICT_TEXT, aboutReason: false };
  }
  return {
    message: describeError(error),
    aboutReason: error instanceof ApiError && REASON_CODES.has(error.code),
  };
}

/**
 * "Send back": `POST .../return` with the reason and the version the view holds. The answer (the
 * Ticket, now in the Loop's first column) is written into the card's query at once, the columns,
 * the plan and the Loop are fetched again, and a screen reader hears that the work was sent back.
 * A refusal is kept for the dialog to show as the server said it (`refusal`), and the Ticket is
 * fetched again, so a Ticket that moved meanwhile shows where it stands.
 */
export function useTicketReturn({
  boardId,
  loopId,
  card,
  refresh,
}: {
  boardId: string;
  loopId: string;
  card: Card;
  refresh: () => void;
}) {
  const queryClient = useQueryClient();
  const announce = useAnnounce();
  const mutation = useMutation({
    mutationFn: (reason: string) =>
      api.returnTicket({ boardId, loopId, cardId: card.id }, { version: card.version, reason }),
    onSuccess: (updated: Card) => {
      queryClient.setQueryData<CardDetail>(keys.card(boardId, loopId, card.id), (current) =>
        current ? { ...current, ...updated } : current,
      );
      void queryClient.invalidateQueries({ queryKey: keys.readiness(boardId, loopId) });
      void queryClient.invalidateQueries({ queryKey: keys.lists(boardId, loopId) });
      void queryClient.invalidateQueries({ queryKey: keys.loop(boardId, loopId) });
      refresh();
      announce("Work sent back");
    },
    onError: refresh,
  });

  return {
    pending: mutation.isPending,
    refusal: mutation.error === null ? null : refusalOf(mutation.error),
    /** Resolves true once the server took the return. */
    send: async (reason: string): Promise<boolean> => {
      try {
        await mutation.mutateAsync(reason);
        return true;
      } catch {
        return false;
      }
    },
  };
}
