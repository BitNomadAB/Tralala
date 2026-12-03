/** What `answered` reads of a TanStack query: `isPending` stays true until data or an error comes. */
export interface Answerable {
  readonly isPending: boolean;
}

/**
 * Whether every query has answered, with data or with an error. Until then a view knows nothing
 * yet, so it draws a placeholder and decides nothing: a button offered or withheld on a default is
 * a guess. A failed query counts as answered, as `runsAnswered` in useGenerationRun does, so a
 * person is never locked out of something the server still checks; the view shows the failure. A
 * query switched off (`enabled: false`) has no data and stays pending: leave it out until it is on.
 */
export function answered(...queries: readonly Answerable[]): boolean {
  return queries.every((query) => !query.isPending);
}
