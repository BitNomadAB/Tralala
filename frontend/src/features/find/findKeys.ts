/**
 * The keys that move the focus to the search field, as a pure rule: Ctrl+E everywhere, also from a
 * text field; Ctrl+K and a double Shift only outside one, so the editing keys of the text fields
 * (Ctrl+K makes a link in a Markdown field) and typing capitals keep working. Cmd stands in for
 * Ctrl on a Mac, as in the Markdown field's shortcuts. While a dialog is open nothing happens: the
 * dialog holds the focus.
 */

/**
 * A double Shift is two lone Shift presses, the second released at most this long after the first
 * was pressed down.
 */
export const DOUBLE_SHIFT_MS = 500;

/** What the rule reads from a key event (a `KeyboardEvent` has all of it). */
export interface KeyPress {
  type: string;
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  repeat: boolean;
}

/** Where the key was pressed. */
export interface KeyPlace {
  inTextField: boolean;
  dialogOpen: boolean;
}

/**
 * The Shift presses seen so far: when the Shift held down now went down, while no other key has
 * come with it, and when the last lone Shift press (down and up with no other key) went down.
 */
export interface ShiftMemory {
  downAt: number | null;
  firstAt: number | null;
}

export const NO_SHIFT: ShiftMemory = { downAt: null, firstAt: null };

/** Whether to open the field, and what is remembered of the Shift presses for the next event. */
export interface ShortcutVerdict {
  open: boolean;
  shift: ShiftMemory;
}

function withCommand(press: KeyPress, letter: string): boolean {
  return (
    (press.ctrlKey || press.metaKey) &&
    !press.altKey &&
    !press.shiftKey &&
    press.key.toLowerCase() === letter
  );
}

function loneShift(press: KeyPress): boolean {
  return press.key === "Shift" && !press.ctrlKey && !press.metaKey && !press.altKey;
}

/** A key going down: Ctrl+E and Ctrl+K open at once, a lone Shift starts a press. */
function onKeyDown(press: KeyPress, place: KeyPlace, shift: ShiftMemory, now: number) {
  // A Shift held down repeats its key down; that is no new press.
  if (press.key === "Shift" && press.repeat) return { open: false, shift };
  if (place.dialogOpen) return { open: false, shift: NO_SHIFT };
  if (withCommand(press, "e")) return { open: true, shift: NO_SHIFT };
  if (place.inTextField) return { open: false, shift: NO_SHIFT };
  if (withCommand(press, "k")) return { open: true, shift: NO_SHIFT };
  // Any other key, Shift with Ctrl, Cmd or Alt among them, breaks the pair.
  if (!loneShift(press)) return { open: false, shift: NO_SHIFT };
  return { open: false, shift: { downAt: now, firstAt: shift.firstAt } };
}

/** A key coming up: a lone Shift press ends, and the second one in time opens the field. */
function onKeyUp(press: KeyPress, place: KeyPlace, shift: ShiftMemory, now: number) {
  if (press.key !== "Shift") return { open: false, shift };
  if (shift.downAt === null || place.dialogOpen || place.inTextField) {
    return { open: false, shift: NO_SHIFT };
  }
  if (shift.firstAt !== null && now - shift.firstAt <= DOUBLE_SHIFT_MS) {
    return { open: true, shift: NO_SHIFT };
  }
  return { open: false, shift: { downAt: null, firstAt: shift.downAt } };
}

/**
 * The verdict on one key event (`keydown` or `keyup`) at `now` (milliseconds), given what is
 * remembered of the Shift presses. A Shift press counts only when no other key goes down between
 * its down and its up, so Shift used with another key is no part of a double Shift; the field
 * opens when the second Shift comes up, since only then is it known to have been pressed alone.
 */
export function findShortcut(
  press: KeyPress,
  place: KeyPlace,
  shift: ShiftMemory,
  now: number,
): ShortcutVerdict {
  if (press.type === "keydown") return onKeyDown(press, place, shift, now);
  if (press.type === "keyup") return onKeyUp(press, place, shift, now);
  return { open: false, shift };
}

/** Input types that take no typed text: a key pressed on one is not typing. */
const NOT_TEXT = new Set([
  "button",
  "checkbox",
  "color",
  "file",
  "hidden",
  "image",
  "radio",
  "range",
  "reset",
  "submit",
]);

/** Whether `target` takes typed text: a text input, a textarea, a select or editable content. */
export function isTextField(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  if (target instanceof HTMLInputElement) return !NOT_TEXT.has(target.type);
  if (target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement) return true;
  return target.closest('[contenteditable]:not([contenteditable="false"])') !== null;
}
