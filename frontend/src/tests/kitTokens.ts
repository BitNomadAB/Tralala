import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { ThemeKit } from "@/themes/theme";

// A path from this file; jsdom replaces URL, which node:fs then refuses as a file URL.
const css = readFileSync(join(import.meta.dirname, "../index.css"), "utf8");

/**
 * The blocks of index.css that set a kit's palette on <html> in a mode, in the order the cascade
 * applies them: CareNomad's dark and light blocks are the base every kit starts from.
 */
function selectors(kit: ThemeKit, mode: "dark" | "light"): string[] {
  const kitBlocks =
    kit === "carenomad"
      ? []
      : [
          `:root[data-theme-kit="${kit}"]`,
          ...(mode === "light" ? [`:root[data-theme-kit="${kit}"][data-theme="light"]`] : []),
        ];
  return [":root", ...(mode === "light" ? [':root[data-theme="light"]'] : []), ...kitBlocks];
}

function declarations(selector: string): [string, string][] {
  const opening = `\n${selector} {\n`;
  const start = css.indexOf(opening);
  if (start < 0) throw new Error(`index.css has no block ${selector}`);
  const body = css.slice(start + opening.length, css.indexOf("\n}", start));
  return [...body.matchAll(/--([\w-]+):\s*([^;]+);/g)].map(([, name = "", value = ""]) => [
    name,
    value.trim(),
  ]);
}

/** A token of a kit in a mode as the browser computes it on <html>, `var(--other)` followed. */
export function kitToken(kit: ThemeKit, mode: "dark" | "light", name: string): string {
  const tokens = new Map(selectors(kit, mode).flatMap(declarations));
  const resolve = (token: string): string => {
    const value = tokens.get(token);
    if (value === undefined) throw new Error(`--${token} is not defined for ${kit} ${mode}`);
    const reference = /^var\(--([\w-]+)\)$/.exec(value)?.[1];
    return reference === undefined ? value : resolve(reference);
  };
  return resolve(name);
}
