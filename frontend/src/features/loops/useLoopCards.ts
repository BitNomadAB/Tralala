import { useQueries, useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { api } from "@/lib/api";
import { keys } from "@/lib/queries";
import type { BoardList, Card, TicketSearchFilters } from "@/lib/types";
import { LIST_LIMIT } from "./loopUi";
import { ticketHrefResolver } from "./ticketLinks";

/** One column's answer: the cards the server sent and how many the column holds. */
export interface ColumnPage {
  items: Card[];
  total: number;
}

/** The Kanban's filters: words, a priority and overdue only. */
export interface TicketFilters {
  q: string;
  priority: "" | Card["priority"];
  overdue: boolean;
}

export const NO_FILTERS: TicketFilters = { q: "", priority: "", overdue: false };

/** How many Tickets the filters match, in words: "No Tickets match", "1 Ticket matches". */
export function matchText(count: number): string {
  if (count === 0) return "No Tickets match";
  return count === 1 ? "1 Ticket matches" : `${String(count)} Tickets match`;
}

/**
 * `matchText`, and when the server sent fewer matches than it counts (`shown`), how many are
 * shown: "250 Tickets match, 200 are shown".
 */
export function matchShownText(count: number, shown: number): string {
  const matches = matchText(count);
  return shown < count ? `${matches}, ${String(shown)} are shown` : matches;
}

/**
 * What an empty column says: where cards go while no filter is set, else that the search is still
 * under way or that none of its Tickets match.
 */
export function emptyColumnText(filtering: boolean, matchCount: number | null): string {
  if (!filtering) return "Drop cards here";
  return matchCount === null ? "Filtering…" : "No Tickets match the filter";
}

/**
 * The Loop's cards column by column (the query keys the drag and drop writes to), the columns whose
 * cards have not answered yet (`pendingLists`, so a column never shows 0 before its answer), the
 * ids the filters match, how many match and the resolver that links a Ticket key in a text to that
 * Ticket when this Loop has it.
 *
 * A new filter keeps what the Kanban shows until its own answer comes: the matches of the filter
 * before, or every card when there was none, so the columns do not empty at every key. Meanwhile
 * `filtering` is true and `matchCount` null, so nothing counts or announces the old matches as the
 * new answer. `matchingIds` is null while every card is shown; `searchError` is a search that
 * failed, which keeps what was shown.
 */
export function useLoopCards({
  boardId,
  loopId,
  lists,
  filters,
}: {
  boardId: string;
  loopId: string;
  lists: BoardList[];
  filters: TicketFilters;
}) {
  const cardQueries = useQueries({
    queries: lists.map((list) => ({
      queryKey: keys.listCards(boardId, loopId, list.id, LIST_LIMIT),
      queryFn: () => api.listCardPage(boardId, loopId, { list_id: list.id, limit: LIST_LIMIT }),
      enabled: Boolean(boardId && loopId),
    })),
  });

  const cardsByList = useMemo(() => {
    const map: Record<string, Card[]> = {};
    lists.forEach((list, index) => {
      map[list.id] = cardQueries[index]?.data?.items ?? [];
    });
    return map;
  }, [lists, cardQueries]);

  // How many cards each column holds, as the server counts them: more than it sent when cut.
  const totalsByList = useMemo(() => {
    const map: Record<string, number> = {};
    lists.forEach((list, index) => {
      const answer = cardQueries[index]?.data;
      if (answer) map[list.id] = answer.total;
    });
    return map;
  }, [lists, cardQueries]);

  const pendingLists = useMemo(
    () =>
      new Set(lists.filter((_, index) => cardQueries[index]?.isPending !== false).map((l) => l.id)),
    [lists, cardQueries],
  );

  // A Ticket key in a description links to that Ticket when this Loop has it; others stay text.
  const ticketHref = useMemo(
    () => ticketHrefResolver(boardId, loopId, Object.values(cardsByList).flat()),
    [boardId, loopId, cardsByList],
  );

  const filtersActive = Boolean(filters.q.trim() || filters.priority || filters.overdue);
  const search: TicketSearchFilters = {
    q: filters.q.trim() || undefined,
    priority: filters.priority || undefined,
    overdue: filters.overdue || undefined,
    limit: 200,
  };
  const searchQuery = useQuery({
    queryKey: keys.search(boardId, loopId, search),
    queryFn: () => api.searchCards(boardId, loopId, search),
    enabled: Boolean(boardId && loopId) && filtersActive,
  });

  // The matches of the filters as they are now, once their answer has come.
  const answer = filtersActive && searchQuery.isSuccess ? searchQuery.data.items : undefined;
  const fresh = useMemo(() => answer && new Set(answer.map((card) => card.id)), [answer]);
  // What the columns show: the fresh matches, else what they showed before (null: every card).
  const [shown, setShown] = useState<ReadonlySet<string> | null>(null);
  const matchingIds = filtersActive ? (fresh ?? shown) : null;
  if (matchingIds !== shown) setShown(matchingIds);

  const filtering = filtersActive && fresh === undefined && !searchQuery.isError;
  // The server counts every match; it sends at most the search's limit of them.
  const matchCount =
    answer && searchQuery.isSuccess ? (searchQuery.data.meta?.total ?? answer.length) : null;
  const matchShown = answer ? answer.length : null;
  const searchError = filtersActive ? searchQuery.error : null;

  return {
    cardsByList,
    totalsByList,
    pendingLists,
    ticketHref,
    matchingIds,
    matchCount,
    matchShown,
    filtering,
    searchError,
  };
}
