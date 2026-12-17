import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { answered } from "@/lib/answered";
import { api } from "@/lib/api";
import {
  keys,
  useActivity,
  useBoardPeople,
  useLabels,
  useLists,
  useLoop,
  useReadiness,
} from "@/lib/queries";
import type { TicketRef } from "@/lib/types";
import { useCardEvents } from "./useCardEvents";
import { useTicketChanged } from "./useTicketChanged";

/**
 * What the Ticket view reads: the card with its checklists and comments, the Loop's columns, the
 * Loop (whose stage words why the notes are read-only), the plan's readiness (the Phase's name and the dependencies),
 * the board's labels and people, and the card's history. Over the Kanban these are the queries the
 * Loop page already holds, so the dialog fetches only the card's own. `refresh` refetches whatever
 * a change of the card touches; `live` says the card's events are followed. `changed` says the
 * Ticket was changed elsewhere since it was read (`useTicketChanged`), and `reload` reads it again
 * with the plan it stands in.
 *
 * Whether the Ticket takes a change (`readOnly`) or a comment (`canComment`) is the server's word,
 * answered with the card (`read_only`, `can_comment`), so the view never decides it.
 *
 * `settled` says every answer a decision of the view builds on has come (or failed): the Loop; the
 * columns, which make the main button Start work or
 * Mark complete; the plan, which names the Phase and what the Ticket depends on; and the labels and
 * the people its menus offer. The view draws the Ticket only once they have, so no button is
 * offered and then taken away. A failed answer counts, so nobody is locked out: the server still
 * checks every write. `columnsFailed` says the columns could not be read, when the main button is
 * not offered at all, since which one it is cannot be known.
 */
export function useTicketData(boardId: string, loopId: string, cardId: string) {
  const queryClient = useQueryClient();
  const ticket: TicketRef = { boardId, loopId, cardId };
  const card = useQuery({
    queryKey: keys.card(boardId, loopId, cardId),
    queryFn: () => api.getCard(ticket),
  });
  const loop = useLoop(boardId, loopId);
  const lists = useLists(boardId, loopId);
  const readiness = useReadiness(boardId, loopId);
  const labels = useLabels(boardId);
  const people = useBoardPeople(boardId);
  const activity = useActivity(boardId, cardId);

  const refresh = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: keys.card(boardId, loopId, cardId) });
    void queryClient.invalidateQueries({ queryKey: keys.loopCardsPrefix(boardId, loopId) });
    void queryClient.invalidateQueries({ queryKey: keys.activity(boardId, cardId) });
    void queryClient.invalidateQueries({ queryKey: keys.activity(boardId) });
    void queryClient.invalidateQueries({ queryKey: keys.mentions(boardId, loopId, cardId) });
    void queryClient.invalidateQueries({ queryKey: keys.cardNotes(boardId, loopId, cardId) });
  }, [queryClient, boardId, loopId, cardId]);

  const live = useCardEvents(ticket, refresh);
  const { changed, reload } = useTicketChanged(ticket, card, () => {
    refresh();
    void queryClient.invalidateQueries({ queryKey: keys.readiness(boardId, loopId) });
  });

  // The view draws the Ticket once the card has answered; until then nothing is offered.
  const readOnly = card.data?.read_only !== false;
  const canComment = card.data?.can_comment === true;
  const settled = answered(loop, lists, readiness, labels, people);

  return {
    card,
    loop: loop.data,
    lists: lists.data ?? [],
    columnsFailed: lists.data === undefined && lists.isError,
    readiness: readiness.data,
    labels: labels.data ?? [],
    people: people.data ?? [],
    /** The card's history, undefined until it has answered (or when it failed). */
    history: activity.data,
    historyError: activity.error,
    refresh,
    live,
    changed,
    reload,
    readOnly,
    canComment,
    settled,
  };
}
