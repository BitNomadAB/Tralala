import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Paths from this file; jsdom replaces URL, which node:fs then refuses as a file URL.
const FRONTEND = join(import.meta.dirname, "../..");
const config = readFileSync(join(FRONTEND, "eslint.config.js"), "utf8");

/** The entries of eslint.config.js's LOADING_TEXT_NOT_YET_CONVERTED, in their order. */
function notYetConverted(): string[] {
  const list = /const LOADING_TEXT_NOT_YET_CONVERTED = \[([^\]]*)\];/.exec(config)?.[1];
  if (list === undefined) throw new Error("eslint.config.js has no LOADING_TEXT_NOT_YET_CONVERTED");
  return [...list.matchAll(/"([^"]+)"/g)].map(([, path = ""]) => path);
}

/** A loading text as the lint rule sees one: "Loading" or "Reading" up to an ellipsis. */
const LOADING_TEXT = /(Loading|Reading)\b[^"`<>\n]*(…|\.\.\.)/;

describe("the files not yet converted to the placeholder", () => {
  const files = notYetConverted();

  it("are listed once each, in order", () => {
    expect(files).toEqual([...new Set(files)].sort());
  });

  it("each still write a loading text of their own, so the list only shrinks", () => {
    const stale = files.filter((file) => {
      const path = join(FRONTEND, file);
      return !existsSync(path) || !LOADING_TEXT.test(readFileSync(path, "utf8"));
    });
    expect(stale).toEqual([]);
  });
});
