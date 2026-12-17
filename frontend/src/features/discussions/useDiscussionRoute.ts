import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useToast } from "@/components/ui/useToast";
import { answered } from "@/lib/answered";
import { api } from "@/lib/api";
import { apiErrorDescription } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import type { Discussion } from "@/lib/types";
import { routableBoards, routeRequest } from "./routeRules";

/** The boards a route may name are read in one page; an installation has far fewer. */
const BOARD_FILTERS = { limit: 100 };

/**
 * Changing a global thread's route: the project boards to choose from (read only while the choice
 * is open) and the request. The thread on screen takes the server's answer at once and the lists
 * are read again; a refusal is a toast with the server's reason.
 */
export function useDiscussionRoute(boardId: string, discussionId: string, choosing: boolean) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const boards = useQuery({
    queryKey: keys.boards(BOARD_FILTERS),
    queryFn: () => api.listBoards(BOARD_FILTERS),
    enabled: choosing,
  });
  const save = useMutation({
    mutationFn: (value: string) =>
      api.setDiscussionRoute(boardId, discussionId, routeRequest(value)),
    onSuccess: (saved: Discussion) => {
      queryClient.setQueryData<Discussion>(keys.discussion(boardId, discussionId), saved);
      void queryClient.invalidateQueries({ queryKey: keys.discussions(boardId) });
    },
    onError: (error: Error) => {
      toast.push({
        title: "Could not change the route",
        description: apiErrorDescription(error),
        variant: "error",
      });
    },
  });
  return {
    boards: choosing ? routableBoards(boards.data?.items ?? []) : [],
    /** The boards are still being read, so the choice is not offered yet. */
    loading: choosing && !answered(boards),
    save: (value: string) => {
      save.mutate(value);
    },
    busy: save.isPending,
  };
}
