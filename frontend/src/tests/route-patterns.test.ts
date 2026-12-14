import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ROUTE_PATTERNS, routePattern } from "@/app/routePatterns";

const BOARD = "2d7d760c-8bb9-4ad3-90b5-7b763a30bae2";
const LOOP = "3eb8e8f2-f9b0-4459-ac72-ccca913279ef";
const CARD = "2274eaa0-1ec1-5740-aa54-38e8e8235ff0";

describe("route patterns", () => {
  it("lists exactly the paths App.tsx declares", () => {
    const app = readFileSync(join(import.meta.dirname, "../app/App.tsx"), "utf8");
    const declared = [...app.matchAll(/\bpath="([^"]+)"/g)].map((match) => match[1]);
    expect([...declared].sort()).toEqual([...ROUTE_PATTERNS].sort());
  });

  it.each([
    [`/boards/${BOARD}`, "/boards/:boardId"],
    [`/boards/${BOARD}/loops/${LOOP}`, "/boards/:boardId/loops/:loopId"],
    [
      `/boards/${BOARD}/loops/${LOOP}/tickets/${CARD}`,
      "/boards/:boardId/loops/:loopId/tickets/:cardId",
    ],
    [
      `/boards/${BOARD}/loops/${LOOP}/tickets/${CARD}/discussions/d-1`,
      "/boards/:boardId/loops/:loopId/tickets/:cardId/discussions/:discussionId",
    ],
    [`/boards/${BOARD}/discussions/d-1`, "/boards/:boardId/discussions/:discussionId"],
    [`/boards/${BOARD}/history`, "/boards/:boardId/history"],
    [`/boards/${BOARD}/reference`, "/boards/:boardId/reference"],
    ["/settings/log", "/settings/log"],
    ["/settings/agents/agent-1", "/settings/agents/:agentId"],
    ["/", "/"],
    ["/login", "/login"],
  ])("names %s by its pattern", (pathname, pattern) => {
    expect(routePattern(pathname)).toBe(pattern);
  });

  it("names an address no route matches by the catch-all", () => {
    expect(routePattern(`/boards/${BOARD}/nothing/here`)).toBe("*");
    expect(routePattern("/unknown")).toBe("*");
  });
});
