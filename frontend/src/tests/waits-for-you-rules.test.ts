import { afterEach, describe, expect, it, vi } from "vitest";
import {
  readWaitsCollapsed,
  storeWaitsCollapsed,
  WAITS_COLLAPSED_KEY,
} from "@/features/boards/waitsCollapsed";
import { pageCount, pageItems, pageWindow, rangeText } from "@/features/boards/waitsPaging";

const ROWS = Array.from({ length: 23 }, (_, index) => index + 1);

describe("paging Waits for you", () => {
  it("fills ten rows a page, and an empty list still has one page", () => {
    expect(pageCount(0)).toBe(1);
    expect(pageCount(10)).toBe(1);
    expect(pageCount(11)).toBe(2);
    expect(pageCount(23)).toBe(3);
  });

  it("lists the rows of the page asked for, in their order", () => {
    expect(pageItems(ROWS, pageWindow(0, ROWS.length))).toEqual(ROWS.slice(0, 10));
    expect(pageItems(ROWS, pageWindow(1, ROWS.length))).toEqual(ROWS.slice(10, 20));
    expect(pageItems(ROWS, pageWindow(2, ROWS.length))).toEqual([21, 22, 23]);
  });

  it("clamps a page past the last one to the last, and one before the first to the first", () => {
    expect(pageWindow(5, 23)).toEqual({ page: 2, pages: 3, start: 20, end: 23 });
    // The list shrank from 23 rows to 12 while the third page was shown.
    expect(pageWindow(2, 12)).toEqual({ page: 1, pages: 2, start: 10, end: 12 });
    expect(pageWindow(-1, 23)).toEqual({ page: 0, pages: 3, start: 0, end: 10 });
    expect(pageWindow(3, 0)).toEqual({ page: 0, pages: 1, start: 0, end: 0 });
  });

  it("says which rows are shown and how many there are", () => {
    expect(rangeText(pageWindow(0, 20), 20)).toBe("1–10 of 20");
    expect(rangeText(pageWindow(1, 20), 20)).toBe("11–20 of 20");
    expect(rangeText(pageWindow(2, 23), 23)).toBe("21–23 of 23");
    expect(rangeText(pageWindow(1, 11), 11)).toBe("11 of 11");
  });
});

describe("remembering a collapsed Waits for you", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.removeItem(WAITS_COLLAPSED_KEY);
  });

  it("starts expanded, remembers collapsed and forgets it once expanded again", () => {
    expect(readWaitsCollapsed()).toBe(false);
    storeWaitsCollapsed(true);
    expect(localStorage.getItem(WAITS_COLLAPSED_KEY)).toBe("true");
    expect(readWaitsCollapsed()).toBe(true);
    storeWaitsCollapsed(false);
    expect(localStorage.getItem(WAITS_COLLAPSED_KEY)).toBeNull();
    expect(readWaitsCollapsed()).toBe(false);
  });

  it("reads anything but its own word as expanded", () => {
    localStorage.setItem(WAITS_COLLAPSED_KEY, "yes");
    expect(readWaitsCollapsed()).toBe(false);
  });

  it("stays expanded and quiet when the browser refuses its storage", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("Blocked", "SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("Full", "QuotaExceededError");
    });
    expect(readWaitsCollapsed()).toBe(false);
    expect(() => {
      storeWaitsCollapsed(true);
    }).not.toThrow();
  });
});
