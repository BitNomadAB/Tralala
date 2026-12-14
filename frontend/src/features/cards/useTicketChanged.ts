import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { boardChangesQuery } from "@/app/useBoardChanges";
import { api } from "@/lib/api";
import type { CardDetail } from "@/lib/types";

/**
 * What tells one state of a Ticket from another: the card as the server answers it, whole. That
 * takes in what other Tickets decide for it as well (whether it is ready, what holds it up, whose
 * confirmation it awaits), since the person reads and decides on that too.
 */
export function ticketFingerprint(card: CardDetail): string {
  return JSON.stringify(card);
}

/** One look at the server: the Ticket as it was shown then, and as the server held it. */
interface Look {
  shown: string;
  server: string;
}

/**
 * Whether the Ticket on screen is behind the server: changed by an agent, by another person or in
 * another tab since it was read. The Ticket itself is never read again under the person, who may be
 * typing; `changed` only says so, and `reload` reads it again when the person asks.
 *
 * It rides on the board's change marker (`useBoardChanges`, which the page's header keeps asking
 * for): when the marker moves, the card is read once beside the view, without touching the view's
 * query, and compared with what is shown. The person's own saves do not count, because each one
 * writes its answer into the shown card or reads it again, so the two agree. A look waits while a
 * change of the person's own is on its way or the shown card is being read, and is taken up with the
 * marker's next answer; a look that was made against an earlier state of the shown card says
 * nothing, so the line goes away once the card is read again.
 */
export function useTicketChanged(
  boardId: string,
  loopId: string,
  cardId: string,
  card: UseQueryResult<CardDetail>,
  refresh: () => void,
) {
  const queryClient = useQueryClient();
  const { data: marker, dataUpdatedAt } = useQuery({
    ...boardChangesQuery(boardId),
    enabled: false,
  });
  const shown = card.data ? ticketFingerprint(card.data) : null;
  const fetching = card.isFetching;
  const [look, setLook] = useState<Look | null>(null);
  // The marker the last look was made at; the first one is only where the view starts from.
  const lookedAt = useRef<string | null>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  // `dataUpdatedAt` is a dependency so that a look which had to wait is taken up with the marker's
  // next answer, although the marker is the same.
  useEffect(() => {
    if (marker === undefined || shown === null) return;
    if (lookedAt.current === null) {
      lookedAt.current = marker;
      return;
    }
    if (lookedAt.current === marker) return;
    if (queryClient.isMutating() > 0 || fetching) return;
    lookedAt.current = marker;
    api.getCard(boardId, loopId, cardId).then(
      (server) => {
        if (mounted.current) setLook({ shown, server: ticketFingerprint(server) });
      },
      // A read that fails says nothing; the next change of the board looks again.
      () => undefined,
    );
  }, [marker, dataUpdatedAt, shown, fetching, queryClient, boardId, loopId, cardId]);

  const changed = look !== null && look.shown === shown && look.server !== shown;
  return {
    changed,
    reload: () => {
      setLook(null);
      refresh();
    },
  };
}
