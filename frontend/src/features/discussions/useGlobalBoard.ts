import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { keys } from "@/lib/queries";
import { isGlobalBoardMissing } from "./globalThreadRules";

/**
 * The board of global threads, whose id the Discussions page lists and asks by. Its id does not
 * change, so it is read again only after five minutes; a board that does not exist yet
 * (`global_board_missing`) is not asked for again at once.
 */
export function useGlobalBoard() {
  return useQuery({
    queryKey: keys.globalBoard,
    queryFn: () => api.getGlobalBoard(),
    staleTime: 5 * 60_000,
    retry: (failures, error) => !isGlobalBoardMissing(error) && failures < 1,
  });
}
