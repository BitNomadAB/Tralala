/**
 * "50 of 60 boards are shown." when a list holds fewer rows than the server counts (`total`), or
 * null when it holds them all or the server gave no count. `things` is the plural noun.
 */
export function shownOf(shown: number, total: number | undefined, things: string): string | null {
  if (total === undefined || total <= shown) return null;
  return `${shown} of ${total} ${things} are shown.`;
}
