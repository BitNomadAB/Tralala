/** Every request no handler answered during the test, as "METHOD url". */
const unanswered: string[] = [];

/** Notes a request, or another network frame, that no handler answered: "METHOD url". */
export function noteUnanswered(what: string): void {
  unanswered.push(what);
}

/**
 * Fails when a request went unanswered since the last call, naming each one, and starts the list
 * again either way: `src/tests/setup.ts` calls it after every test.
 */
export function requireAllAnswered(): void {
  const missed = unanswered.splice(0);
  if (missed.length > 0) {
    throw new Error(`No handler answered ${missed.join(", ")}; the test needs one for each.`);
  }
}
