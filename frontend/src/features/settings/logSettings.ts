import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { keys } from "@/lib/queries";

/**
 * How long the log keeps its rows. The log page waits for it with the rows, so the page draws one
 * placeholder for both; LogKeepDays reads the same query. Only an administrator asks.
 */
export function useLogSettings(enabled = true) {
  return useQuery({ queryKey: keys.logSettings, queryFn: () => api.getLogSettings(), enabled });
}
