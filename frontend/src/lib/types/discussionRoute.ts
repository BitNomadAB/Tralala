/** A board, repository or agent a global thread's route names: its id and its name. */
export interface RoutePoint {
  id: string;
  name: string;
}

/** Who set a global thread's route: its roles' answers, the opener, or a signed-in person. */
export type RouteSource = "role" | "opener" | "person";

/**
 * Where a global thread is routed. Three empty lists: it is not routed and stays global; `source`
 * is null until anyone set a route.
 */
export interface DiscussionRoute {
  boards: RoutePoint[];
  repositories: RoutePoint[];
  agents: RoutePoint[];
  source: RouteSource | null;
  changed_at: string | null;
}

/** Where the organisation's roles stand on a global thread, with a plain sentence for people. */
export interface DiscussionRoles {
  state: "no_roles" | "answering" | "answered" | "failed" | "not_started";
  reason: string | null;
  message: string;
}

/** What an organisation role's answer said about where the question belongs. */
export interface DiscussionRouting {
  guidance: string;
  route: Omit<DiscussionRoute, "source" | "changed_at">;
  /** Names the overview does not hold, so Tralala struck them. */
  struck: string[];
}

/** A route as the opener or a person sets it: names or ids, at most three of each. */
export interface DiscussionRouteInput {
  boards?: string[];
  repositories?: string[];
  agents?: string[];
}
