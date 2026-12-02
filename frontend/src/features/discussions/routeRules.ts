import type { Board, DiscussionRoute, DiscussionRouteInput } from "@/lib/types";

/**
 * The words of a global thread's route: where its question belongs, as the organisation's roles
 * pointed it out or the one who asked (or a person) set it. Without a route the thread stays
 * global.
 */

/** The line's lead: "Routed to Shop, shop-api". */
export const ROUTED_TO = "Routed to";

/** What the line says while the thread has no route. */
export const NOT_ROUTED = "Not routed: the thread stays global.";

/** The button that turns into the choice of a board. */
export const CHANGE_ROUTE = "Change route";

/** The choice's accessible name: "Route to: Shop". */
export const ROUTE_TO = "Route to";

/** The choice that clears the route. */
export const NO_ROUTE = "No route, stays global";

/** The value of the choice that keeps a route of repositories or agents as it is. */
export const KEEP = "keep";

/** Every name the route holds, boards first, then repositories and agents. */
export function routeNames(route: DiscussionRoute): string[] {
  return [...route.boards, ...route.repositories, ...route.agents].map((point) => point.name);
}

/** The names after "Routed to", or null while the thread is not routed. */
export function routedNames(route: DiscussionRoute): string | null {
  const names = routeNames(route);
  return names.length > 0 ? names.join(", ") : null;
}

/** Who set the route, in a few words for the muted line beside it; null before anyone did. */
export function routeSource(route: DiscussionRoute): string | null {
  switch (route.source) {
    case "role":
      return "pointed out by the organisation's roles";
    case "opener":
      return "set by the one who asked";
    case "person":
      return "set by a person";
    default:
      return null;
  }
}

/** The project boards a person may route to: neither the global board nor an archived one. */
export function routableBoards(boards: readonly Board[]): Board[] {
  return boards.filter((board) => !board.is_global && board.status !== "archived");
}

/** The choice's value for the route on screen: its first board, `KEEP`, or "" for none. */
export function routeChoice(route: DiscussionRoute): string {
  const first = route.boards[0];
  if (first) return first.id;
  return routedNames(route) === null ? "" : KEEP;
}

/** What choosing `value` asks the server for: that board alone, or no route at all. */
export function routeRequest(value: string): DiscussionRouteInput {
  return value === "" ? {} : { boards: [value] };
}
