import { describe, expect, it } from "vitest";
import {
  DOUBLE_SHIFT_MS,
  findShortcut,
  isTextField,
  NO_SHIFT,
  type KeyPlace,
  type KeyPress,
  type ShiftMemory,
} from "@/features/find/findKeys";

const OUTSIDE: KeyPlace = { inTextField: false, dialogOpen: false };
const IN_FIELD: KeyPlace = { inTextField: true, dialogOpen: false };
const DIALOG: KeyPlace = { inTextField: false, dialogOpen: true };

function down(key: string, extra: Partial<KeyPress> = {}): KeyPress {
  return {
    type: "keydown",
    key,
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    shiftKey: key === "Shift",
    repeat: false,
    ...extra,
  };
}

function up(key: string): KeyPress {
  return { ...down(key), type: "keyup", shiftKey: false };
}

/** Runs a sequence of [event, time] through the rule; returns each verdict's `open`. */
function run(events: [KeyPress, number][], place: KeyPlace = OUTSIDE): boolean[] {
  let shift: ShiftMemory = NO_SHIFT;
  return events.map(([press, now]) => {
    const verdict = findShortcut(press, place, shift, now);
    shift = verdict.shift;
    return verdict.open;
  });
}

function opens(events: [KeyPress, number][], place: KeyPlace = OUTSIDE): boolean {
  return run(events, place).some(Boolean);
}

describe("Ctrl+E", () => {
  it("opens the field outside and inside a text field, with Ctrl or Cmd", () => {
    expect(opens([[down("e", { ctrlKey: true }), 0]])).toBe(true);
    expect(opens([[down("e", { ctrlKey: true }), 0]], IN_FIELD)).toBe(true);
    expect(opens([[down("E", { metaKey: true }), 0]], IN_FIELD)).toBe(true);
  });

  it("does not open with Shift or Alt added, without Ctrl, or while a dialog is open", () => {
    expect(opens([[down("E", { ctrlKey: true, shiftKey: true }), 0]])).toBe(false);
    expect(opens([[down("e", { ctrlKey: true, altKey: true }), 0]])).toBe(false);
    expect(opens([[down("e"), 0]])).toBe(false);
    expect(opens([[down("e", { ctrlKey: true }), 0]], DIALOG)).toBe(false);
  });
});

describe("Ctrl+K", () => {
  it("opens the field outside a text field, with Ctrl or Cmd", () => {
    expect(opens([[down("k", { ctrlKey: true }), 0]])).toBe(true);
    expect(opens([[down("k", { metaKey: true }), 0]])).toBe(true);
  });

  it("does nothing inside a text field or while a dialog is open", () => {
    expect(opens([[down("k", { ctrlKey: true }), 0]], IN_FIELD)).toBe(false);
    expect(opens([[down("k", { ctrlKey: true }), 0]], DIALOG)).toBe(false);
  });
});

describe("double Shift", () => {
  it("opens when the second lone Shift comes up in time, and not before", () => {
    const events: [KeyPress, number][] = [
      [down("Shift"), 0],
      [up("Shift"), 80],
      [down("Shift"), 200],
      [up("Shift"), 280],
    ];
    expect(run(events)).toEqual([false, false, false, true]);
  });

  it("opens at the limit and not after it", () => {
    const pair = (end: number): [KeyPress, number][] => [
      [down("Shift"), 0],
      [up("Shift"), 50],
      [down("Shift"), end - 50],
      [up("Shift"), end],
    ];
    expect(opens(pair(DOUBLE_SHIFT_MS))).toBe(true);
    expect(opens(pair(DOUBLE_SHIFT_MS + 1))).toBe(false);
  });

  it("starts over after a press that came too late, so the late one can be the first", () => {
    const events: [KeyPress, number][] = [
      [down("Shift"), 0],
      [up("Shift"), 50],
      [down("Shift"), 1000],
      [up("Shift"), 1050],
      [down("Shift"), 1200],
      [up("Shift"), 1250],
    ];
    expect(run(events)).toEqual([false, false, false, false, false, true]);
  });

  it("is not a Shift held down, whose key repeats", () => {
    const events: [KeyPress, number][] = [
      [down("Shift"), 0],
      [down("Shift", { repeat: true }), 30],
      [down("Shift", { repeat: true }), 60],
      [up("Shift"), 90],
    ];
    expect(opens(events)).toBe(false);
  });

  it("is broken by another key between the two Shifts", () => {
    const events: [KeyPress, number][] = [
      [down("Shift"), 0],
      [up("Shift"), 50],
      [down("a"), 100],
      [up("a"), 120],
      [down("Shift"), 200],
      [up("Shift"), 250],
    ];
    expect(opens(events)).toBe(false);
  });

  it("is not a Shift used with another key, first or second", () => {
    const secondWithKey: [KeyPress, number][] = [
      [down("Shift"), 0],
      [up("Shift"), 50],
      [down("Shift"), 100],
      [down("A", { shiftKey: true }), 120],
      [up("A"), 140],
      [up("Shift"), 160],
    ];
    expect(opens(secondWithKey)).toBe(false);
    const firstWithKey: [KeyPress, number][] = [
      [down("Shift"), 0],
      [down("Tab", { shiftKey: true }), 20],
      [up("Shift"), 50],
      [down("Shift"), 100],
      [up("Shift"), 150],
    ];
    expect(opens(firstWithKey)).toBe(false);
    const withCtrl: [KeyPress, number][] = [
      [down("Shift", { ctrlKey: true }), 0],
      [up("Shift"), 50],
      [down("Shift", { ctrlKey: true }), 100],
      [up("Shift"), 150],
    ];
    expect(opens(withCtrl)).toBe(false);
  });

  it("does nothing inside a text field or while a dialog is open", () => {
    const events: [KeyPress, number][] = [
      [down("Shift"), 0],
      [up("Shift"), 50],
      [down("Shift"), 100],
      [up("Shift"), 150],
    ];
    expect(opens(events, IN_FIELD)).toBe(false);
    expect(opens(events, DIALOG)).toBe(false);
  });
});

describe("isTextField", () => {
  it("counts text inputs, textareas, selects and editable content", () => {
    const text = document.createElement("input");
    const search = Object.assign(document.createElement("input"), { type: "search" });
    const editable = document.createElement("div");
    editable.setAttribute("contenteditable", "true");
    const inside = document.createElement("span");
    editable.append(inside);
    for (const target of [
      text,
      search,
      document.createElement("textarea"),
      document.createElement("select"),
      editable,
      inside,
    ]) {
      expect(isTextField(target)).toBe(true);
    }
  });

  it("does not count buttons, checkboxes, the page or content made not editable", () => {
    const checkbox = Object.assign(document.createElement("input"), { type: "checkbox" });
    const off = document.createElement("div");
    off.setAttribute("contenteditable", "false");
    for (const target of [
      checkbox,
      document.createElement("button"),
      document.body,
      off,
      window,
      null,
    ]) {
      expect(isTextField(target)).toBe(false);
    }
  });
});
