import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(import.meta.dirname, "..");

/** The source of a module named by its `@/` import path, the way Vite resolves it here. */
function readModule(path: string): string | null {
  const base = join(SRC, path.replace(/^@\//, ""));
  const file = [".tsx", ".ts"]
    .map((extension) => base + extension)
    .find((name) => existsSync(name));
  return file === undefined ? null : readFileSync(file, "utf8");
}

/** Every module App.tsx declares a page with: `lazyPage(() => import("@/…"), "Name")`. */
function routedPages(app: string): string[] {
  return [...app.matchAll(/lazyPage\(\s*\(\)\s*=>\s*import\("([^"]+)"\)/g)].map(
    ([, path = ""]) => path,
  );
}

/** The routed pages whose module never calls `usePageTitle`, or that cannot be found. */
function pagesWithoutTitle(app: string, read: (path: string) => string | null): string[] {
  return routedPages(app).filter((path) => !/\busePageTitle\(/.test(read(path) ?? ""));
}

/*
 * Each page sets its own document title (WCAG 2.4.2); a page that forgot would keep the title of
 * the page before it. Every page App.tsx declares with `lazyPage` is held to calling the hook.
 */
describe("every routed page's title", () => {
  const app = readFileSync(join(SRC, "app", "App.tsx"), "utf8");

  it("finds every page App.tsx declares with lazyPage", () => {
    // Each call is read, so a page declared some other way fails here instead of going unchecked.
    expect(routedPages(app)).toHaveLength(app.match(/\blazyPage\(/g)?.length ?? 0);
    expect(routedPages(app)).toHaveLength(16);
    expect(routedPages(app)).toContain("@/features/loops/LoopPage");
  });

  it("is set by each of them through usePageTitle", () => {
    expect(pagesWithoutTitle(app, readModule)).toEqual([]);
  });

  it("names a routed page that does not call usePageTitle, or whose module is missing", () => {
    const fixture = [
      'const Titled = lazyPage(() => import("@/pages/Titled"), "Titled");',
      "const Untitled = lazyPage(",
      '  () => import("@/pages/Untitled"),',
      '  "Untitled",',
      ");",
      'const Missing = lazyPage(() => import("@/pages/Missing"), "Missing");',
    ].join("\n");
    const modules: Record<string, string> = {
      "@/pages/Titled": 'export function Titled() { usePageTitle({ page: "log" }); }',
      "@/pages/Untitled": "export function Untitled() { return null; }",
    };
    expect(pagesWithoutTitle(fixture, (path) => modules[path] ?? null)).toEqual([
      "@/pages/Untitled",
      "@/pages/Missing",
    ]);
  });
});
