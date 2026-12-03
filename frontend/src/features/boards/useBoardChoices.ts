import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { keys } from "@/lib/queries";

/**
 * The repositories a board may be about, as the board dialogs offer them. The dialog that shows
 * the picker asks for them, so it can wait for them and draw its form once, with every list in it.
 */
export function useRepositoryChoices() {
  return useQuery({
    queryKey: ["repositories"],
    queryFn: () => api.listRepositories(),
    staleTime: 60_000,
  });
}

/** The agents a board may select, as the board dialogs offer them; see `useRepositoryChoices`. */
export function useAgentChoices() {
  return useQuery({
    queryKey: keys.agents,
    queryFn: () => api.listAgents(),
    staleTime: 60_000,
  });
}
