import { useEffect, useState } from "react";

/** How long a typed filter waits after the last key press before it asks the server. */
export const TYPING_WAIT_MS = 300;

/**
 * A filter typed into a field: the field shows what is typed at once, and `commit` gets it once
 * the typing has paused for `TYPING_WAIT_MS` and `accepts` it (an HTTP code only when it is one).
 * When `value` changes from elsewhere (Back, a link, Clear filters) the field shows it. `commit`
 * and `accepts` should keep their identity between renders, or each render restarts the wait.
 */
export function useTypedFilter(
  value: string,
  commit: (next: string) => void,
  accepts: (draft: string) => boolean,
) {
  const [draft, setDraft] = useState(value);
  const [seen, setSeen] = useState(value);
  if (value !== seen) {
    setSeen(value);
    setDraft(value);
  }
  useEffect(() => {
    if (draft === value || !accepts(draft)) return;
    const timer = window.setTimeout(() => {
      commit(draft);
    }, TYPING_WAIT_MS);
    return () => window.clearTimeout(timer);
  }, [draft, value, commit, accepts]);
  return [draft, setDraft] as const;
}
