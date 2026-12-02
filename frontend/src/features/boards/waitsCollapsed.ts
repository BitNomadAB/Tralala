import { useState } from "react";

/** This browser's memory of "Waits for you" being collapsed; expanded leaves nothing behind. */
export const WAITS_COLLAPSED_KEY = "tralala-waits-for-you-collapsed";

/**
 * Whether the person collapsed "Waits for you" in this browser. Storage that is missing or refuses
 * to be read (a private window, blocked site data) leaves the section expanded.
 */
export function readWaitsCollapsed(): boolean {
  try {
    return localStorage.getItem(WAITS_COLLAPSED_KEY) === "true";
  } catch {
    return false;
  }
}

/** Remembers the choice; storage that refuses it keeps the choice for this visit only. */
export function storeWaitsCollapsed(collapsed: boolean): void {
  try {
    if (collapsed) localStorage.setItem(WAITS_COLLAPSED_KEY, "true");
    else localStorage.removeItem(WAITS_COLLAPSED_KEY);
  } catch {
    // Nothing to do: the section still follows the choice until the page is reloaded.
  }
}

/** Whether "Waits for you" is collapsed, read once on mount, and the toggle that remembers it. */
export function useWaitsCollapsed(): [collapsed: boolean, toggle: () => void] {
  const [collapsed, setCollapsed] = useState(readWaitsCollapsed);
  const toggle = () => {
    const next = !collapsed;
    setCollapsed(next);
    storeWaitsCollapsed(next);
  };
  return [collapsed, toggle];
}
