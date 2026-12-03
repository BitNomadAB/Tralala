/** Answers a test holds back until it lets them go; see `heldAnswers`. */
export interface HeldAnswers {
  /** Resolves once `release` is called, at once if it was: await it in a handler before answering. */
  readonly wait: () => Promise<void>;
  /** Lets every held answer, and every later one, go. */
  readonly release: () => void;
  /** How many requests are being held now. */
  readonly holding: () => number;
}

/**
 * Holds a handler's answer until the test releases it, so a test sees what a view draws while a
 * query has not answered (a placeholder, a button not offered yet), then what it draws after. It
 * waits on the test, never on a clock, so the order is the same on every run:
 *
 *   const answers = heldAnswers();
 *   server.use(http.get(apiPath("/boards"), async () => { await answers.wait(); return ok(page); }));
 *   // ... the state without data ...
 *   answers.release();
 */
export function heldAnswers(): HeldAnswers {
  const waiting: (() => void)[] = [];
  let released = false;
  return {
    wait: () =>
      released
        ? Promise.resolve()
        : new Promise<void>((resolve) => {
            waiting.push(resolve);
          }),
    release: () => {
      released = true;
      for (const resolve of waiting.splice(0)) resolve();
    },
    holding: () => waiting.length,
  };
}
