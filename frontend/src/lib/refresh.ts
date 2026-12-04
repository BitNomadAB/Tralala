/**
 * How often a view of discussions asks the server again while the tab is visible (TanStack Query
 * pauses a `refetchInterval` in a hidden tab, as long as `refetchIntervalInBackground` is not set).
 */

/** The inbox and the lists of threads: what changed comes within half a minute. */
export const LIST_REFRESH_MS = 30_000;

/** A thread whose round runs, and a list that shows one, while no event stream says it moved. */
export const ROUND_REFRESH_MS = 1_500;

/**
 * The interval of a list of threads: faster while any thread in it has a round running, so its
 * answers show as they come, else the list's own.
 */
export function threadListInterval(threads: readonly { run_state: string }[] | undefined): number {
  return threads?.some((thread) => thread.run_state === "running")
    ? ROUND_REFRESH_MS
    : LIST_REFRESH_MS;
}
