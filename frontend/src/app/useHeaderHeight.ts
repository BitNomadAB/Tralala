import { useLayoutEffect, type RefObject } from "react";

/**
 * Keeps the header's height in `--header-height` on the root element, where index.css pads the
 * page's scrolling by it while the header is sticky: a control the keyboard scrolls into view then
 * stops below the header instead of under it (WCAG 2.4.11). The height follows the header as its
 * rows wrap.
 */
export function useHeaderHeight(header: RefObject<HTMLElement | null>): void {
  useLayoutEffect(() => {
    const element = header.current;
    if (!element) return;
    const root = document.documentElement;
    const measure = () => {
      root.style.setProperty("--header-height", `${element.offsetHeight}px`);
    };
    measure();
    // jsdom has no ResizeObserver; every browser the app supports has one.
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(element);
    return () => {
      observer?.disconnect();
      root.style.removeProperty("--header-height");
    };
  }, [header]);
}
