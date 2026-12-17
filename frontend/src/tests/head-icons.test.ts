import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const ROOT = join(import.meta.dirname, "../..");
const head = new DOMParser().parseFromString(
  readFileSync(join(ROOT, "index.html"), "utf8"),
  "text/html",
).head;

/** The `href` of each icon link in the head, by its `type` ("" for the ICO, which names none). */
function icons(): Record<string, string[]> {
  const found: Record<string, string[]> = {};
  for (const link of head.querySelectorAll('link[rel="icon"]')) {
    const type = link.getAttribute("type") ?? "";
    (found[type] ??= []).push(link.getAttribute("href") ?? "");
  }
  return found;
}

describe("the tab icon", () => {
  it("has an SVG version in the head, served from public/", () => {
    const svg = icons()["image/svg+xml"];
    expect(svg).toEqual(["/favicon.svg"]);
    expect(existsSync(join(ROOT, "public", "favicon.svg"))).toBe(true);
  });

  it("is drawn on a square canvas, so the tab does not squeeze the mark", () => {
    const svg = readFileSync(join(ROOT, "public", "favicon.svg"), "utf8");
    const viewBox = /<svg\b[^>]*\bviewBox="([^"]+)"/.exec(svg)?.[1] ?? "";
    const [, , width, height] = viewBox.split(/\s+/).map(Number);
    expect(width).toBeGreaterThan(0);
    expect(width).toBe(height);
  });

  it("keeps the ICO and the PNG versions for a browser without SVG icons", () => {
    const found = icons();
    expect(found[""]).toEqual(["/favicon.ico"]);
    expect(found["image/png"]).toEqual(["/favicon-32x32.png", "/favicon-16x16.png"]);
  });
});
