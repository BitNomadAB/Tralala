import { useEffect, useRef } from "react";
import { findShortcut, isTextField, NO_SHIFT, type ShiftMemory } from "./findKeys";

/** An open dialog holds the focus itself, as `useRouteFocus` reads it. */
const DIALOG = '[role="dialog"], [role="alertdialog"]';

/**
 * Listens on the whole page for the keys `findShortcut` names and calls `open` for them, taking
 * the key from the browser only then (Ctrl+E and Ctrl+K are the browser's own otherwise). A key a
 * control already handled (`defaultPrevented`) is left alone.
 */
export function useFindShortcut(open: () => void): void {
  const shift = useRef<ShiftMemory>(NO_SHIFT);
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented) return;
      const verdict = findShortcut(
        event,
        {
          inTextField: isTextField(event.target),
          dialogOpen: document.querySelector(DIALOG) !== null,
        },
        shift.current,
        event.timeStamp,
      );
      shift.current = verdict.shift;
      if (!verdict.open) return;
      event.preventDefault();
      open();
    }
    window.addEventListener("keydown", onKey);
    window.addEventListener("keyup", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("keyup", onKey);
    };
  }, [open]);
}
