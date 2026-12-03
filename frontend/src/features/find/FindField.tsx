import { Search } from "lucide-react";
import { useId, useRef } from "react";
import { Button } from "@/components/ui/button";
import { useAnnounceWhen } from "@/components/ui/useAnnounce";
import { cn } from "@/lib/utils";
import { FindList } from "./FindList";
import { MAX_FIND_LENGTH, optionId, resultAnnouncement } from "./findRules";
import { useFind, type FindState } from "./useFind";
import { useFindShortcut } from "./useFindShortcut";

/** What the list says when it has no rows to show. */
const STATE_TEXT: Partial<Record<FindState["kind"], string>> = {
  searching: "Searching…",
  failed: "The search failed. Try again.",
  none: "No match",
};

/**
 * The search field in the header, across every board the person may read: a combobox whose list
 * shows the hits in groups (Go to, Boards, Mentioned in discussions, Mentioned in other Tickets).
 * Focus stays in the field: Up and Down move the highlight over all groups, Enter opens the
 * highlighted row, Escape closes the list (and on a second press clears the text). On a narrow
 * screen the field is hidden behind a button that shows it. Ctrl+E (everywhere), Ctrl+K and a
 * double Shift (outside a text field) move the focus into it (`findKeys.ts`).
 */
export function FindField() {
  const input = useRef<HTMLInputElement>(null);
  const find = useFind(input);
  const { state } = find;
  const fieldId = useId();
  const listId = useId();
  const listShown = state.kind === "rows";
  const highlightedRow = listShown ? find.highlightedRow : undefined;
  useAnnounceWhen(find.settled, resultAnnouncement(find.rows.length));
  useFindShortcut(find.focusField);

  return (
    <div
      className={cn(
        "relative flex items-center",
        find.expanded && "order-last basis-full sm:order-none sm:basis-auto",
      )}
    >
      <Button
        variant="ghost"
        size="icon"
        aria-label="Open search"
        aria-expanded={find.expanded}
        aria-controls={fieldId}
        title="Search all boards"
        onClick={find.focusField}
        className={cn("border border-[var(--border)]", find.expanded ? "hidden" : "sm:hidden")}
      >
        <Search size={15} aria-hidden="true" />
      </Button>
      <div
        id={fieldId}
        className={cn("relative w-full sm:w-72", find.expanded ? "block" : "hidden sm:block")}
      >
        <Search
          size={14}
          aria-hidden="true"
          className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]"
        />
        <input
          ref={input}
          type="text"
          role="combobox"
          aria-label="Search all boards"
          aria-autocomplete="list"
          aria-keyshortcuts="Control+E Meta+E Control+K Meta+K"
          aria-expanded={listShown}
          // Point at the list only while it is shown, so each reference resolves.
          aria-controls={listShown ? listId : undefined}
          aria-activedescendant={highlightedRow ? optionId(listId, highlightedRow) : undefined}
          placeholder="Search by key, id or words"
          autoComplete="off"
          spellCheck={false}
          maxLength={MAX_FIND_LENGTH}
          value={find.typed}
          onChange={(event) => find.onChange(event.target.value)}
          onKeyDown={find.onKeyDown}
          onFocus={find.onFocus}
          onBlur={find.onBlur}
          className="h-8 w-full rounded-lg border border-[var(--field-border)] bg-[var(--surface-raised)] pl-8 pr-14 text-sm text-[var(--foreground)] placeholder:text-[var(--muted-foreground)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)]"
        />
        {/* The shortcut, shown where it is used; aria-keyshortcuts says it to a screen reader. */}
        <kbd
          aria-hidden="true"
          className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 rounded border border-[var(--border)] px-1 font-sans text-xs text-[var(--muted-foreground)]"
        >
          Ctrl E
        </kbd>
        {state.kind === "closed" ? null : (
          // Wider than the field from a small screen up, so it opens leftwards from the field's
          // right edge, where the header has room.
          <div className="absolute left-0 top-full z-40 mt-1 max-h-[70vh] w-full overflow-y-auto rounded-lg border border-[var(--border)] bg-[var(--surface)] shadow-lg sm:left-auto sm:right-0 sm:w-[min(32rem,calc(100vw-2rem))]">
            {state.kind === "rows" ? (
              <FindList
                listId={listId}
                groups={state.groups}
                highlightedId={highlightedRow?.id ?? null}
                onChoose={find.choose}
              />
            ) : (
              <p className="m-0 px-3 py-2 text-sm text-[var(--muted-foreground)]">
                {STATE_TEXT[state.kind]}
              </p>
            )}
            {(state.kind === "rows" || state.kind === "none") && state.boards ? (
              <p className="m-0 border-t border-[var(--border-soft)] px-3 py-1.5 text-xs text-[var(--muted-foreground)]">
                {state.boards}
              </p>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
}
