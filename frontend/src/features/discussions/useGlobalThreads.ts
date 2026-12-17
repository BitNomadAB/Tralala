import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/lib/api";
import { keys } from "@/lib/queries";
import { threadListInterval } from "@/lib/refresh";
import { newestPage, type BoardDiscussionFilter } from "./boardDiscussionRules";

/**
 * The global threads under the filter (open or closed), newest activity first, read as a board
 * reads its own threads and under the same key. A change of the filter keeps the threads shown
 * until its own answer has come (`isPlaceholderData` says they are the previous filter's), so the
 * list is not emptied in between; `shown` is the filter whose threads are on screen, so the list
 * is named for what it holds. Asks nothing until the global board's id is known.
 */
export function useGlobalThreads(boardId: string) {
  const [filter, setFilter] = useState<BoardDiscussionFilter>("open");
  const query = useQuery({
    queryKey: keys.boardDiscussions(boardId, filter),
    queryFn: () => api.listDiscussionPage(boardId, { scope: "board", state: filter }),
    enabled: Boolean(boardId),
    select: newestPage,
    // Follows the server while the tab is visible: faster while a thread on screen has a round
    // running, whose answers then show as they come.
    refetchInterval: (current) => threadListInterval(current.state.data?.items),
    placeholderData: keepPreviousData,
  });
  const [shown, setShown] = useState<BoardDiscussionFilter>(filter);
  // Adjusted while rendering, React's way to follow a change: once the filter's own answer is in.
  if (!query.isPlaceholderData && query.data !== undefined && shown !== filter) setShown(filter);
  return { query, filter, setFilter, shown };
}
