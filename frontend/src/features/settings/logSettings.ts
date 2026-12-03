import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

/** The number of days the log keeps its rows, with its limits, cached under this key. */
export const LOG_SETTINGS_KEY = ["log-settings"] as const;

/**
 * How long the log keeps its rows. The log page waits for it with the rows, so the page draws one
 * placeholder for both; LogKeepDays reads the same query. Only an administrator asks.
 */
export function useLogSettings(enabled = true) {
  return useQuery({ queryKey: LOG_SETTINGS_KEY, queryFn: () => api.getLogSettings(), enabled });
}
