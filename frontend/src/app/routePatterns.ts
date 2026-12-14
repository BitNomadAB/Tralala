import { matchPath } from "react-router-dom";

/**
 * Every route path App.tsx declares, as it declares them; `src/tests/route-patterns.test.ts`
 * holds the two lists equal. An error a page caught names its route by one of these, so the log
 * says which page broke without the ids of the address.
 */
export const ROUTE_PATTERNS = [
  "/login",
  "/enrol",
  "/",
  "/boards/:boardId",
  "/boards/:boardId/loops/:loopId",
  "/boards/:boardId/loops/:loopId/tickets/:cardId",
  "/boards/:boardId/loops/:loopId/tickets/:cardId/discussions/:discussionId",
  "/boards/:boardId/discussions/:discussionId",
  "/boards/:boardId/history",
  "/boards/:boardId/reference",
  "/discussions",
  "/settings",
  "/settings/repositories",
  "/settings/log",
  "/settings/templates/:templateId",
  "/settings/roles/:roleId",
  "/settings/agents/:agentId",
  "*",
] as const;

/** The route App.tsx sends an address no other route matches to. */
const CATCH_ALL = "*";

/** The pattern of the route `pathname` is on, or `*` when no route matches it. */
export function routePattern(pathname: string): string {
  return (
    ROUTE_PATTERNS.find(
      (pattern) => pattern !== CATCH_ALL && matchPath({ path: pattern, end: true }, pathname),
    ) ?? CATCH_ALL
  );
}
