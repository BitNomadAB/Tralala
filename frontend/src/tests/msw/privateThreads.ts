import { http } from "msw";
import type {
  Credential,
  Discussion,
  DiscussionMember,
  ParticipantKind,
  PrivateThreadSummary,
} from "@/lib/types";
import { boardThread } from "./boardDiscussions";
import { DISCUSSION_ID } from "./discussions";
import { apiPath, failure, ok } from "./envelope";
import { BOARD_ID } from "./loops";
import { MEMBER } from "./session";

/** The question the private threads in these tests came out of. */
export const QUESTION_ID = "question-1";
export const QUESTION_TITLE = "Which licence text goes in the footer";
export const PRIVATE_TITLE = "The footer licence, between us";

/** A key that wrote in the question, and the person's own key. */
export const WRITER_KEY = { id: "key-actor-writer", name: "codex-desktop" };
export const OWN_KEY = { id: "key-actor-mine", name: "Ada's laptop" };
/** A key the question's route reaches: it works with the routed boards Shop and Billing. */
export const ROUTE_KEY = {
  actor_id: "key-actor-shop",
  name: "shop-agent",
  boards: ["Shop", "Billing"],
};

const AT = "2026-11-08T10:00:00Z";

/** A participant of a private thread. */
export function member(kind: ParticipantKind, id: string, name: string): DiscussionMember {
  return { kind, participant_id: id, name, joined_at: AT };
}

/** The member who opened the private threads here, the person, a key and an agent. */
export const MEMBERS: DiscussionMember[] = [
  member("person", MEMBER.id, MEMBER.name),
  member("person", "user-2", "Grace Hopper"),
  member("key", WRITER_KEY.id, WRITER_KEY.name),
  member("agent", "agent-coordinator", "Coordinator"),
];

/** A private thread as its question lists it; `extra` replaces any field. */
export function privateSummary(
  id: string,
  title: string,
  extra: Partial<PrivateThreadSummary> = {},
): PrivateThreadSummary {
  return {
    discussion_id: id,
    title,
    status: "discussing",
    state: "open",
    closed_by_silence: false,
    created_by_name: MEMBER.name,
    created_at: AT,
    last_activity_at: AT,
    participants: MEMBERS,
    ...extra,
  };
}

/** A private thread on the board (at `DISCUSSION_ID`) out of the question, with `MEMBERS`. */
export function privateThread(extra: Partial<Discussion> = {}): Discussion {
  return boardThread({
    title: PRIVATE_TITLE,
    goal: "Can we keep the old footer until the lawyers answer?",
    mode: "manual",
    participants: [],
    participant_count: 0,
    synthesis: null,
    positions: [],
    runs: [],
    round_count: 0,
    visibility: "private",
    parent_discussion_id: QUESTION_ID,
    members: MEMBERS,
    ...extra,
  });
}

/** The question's detail at `QUESTION_ID`, which a private thread's head reads for its title. */
export function questionHandler(found = true) {
  return http.get(apiPath(`/boards/${BOARD_ID}/discussions/${QUESTION_ID}`), () =>
    found
      ? ok(boardThread({ id: QUESTION_ID, title: QUESTION_TITLE }))
      : failure(404, "not_found", "Discussion not found"),
  );
}

/** A key of the signed-in person's own, as `GET /credentials/mine` lists it. */
export function credential(extra: Partial<Credential> = {}): Credential {
  return {
    id: "credential-1",
    actor_id: OWN_KEY.id,
    actor_name: OWN_KEY.name,
    owner_actor_id: MEMBER.id,
    owner_name: MEMBER.name,
    name: OWN_KEY.name,
    scopes: ["discussions:read", "discussions:write"],
    created_at: AT,
    expires_at: null,
    last_used_at: null,
    revoked_at: null,
    ...extra,
  };
}

/** What opening a private thread was sent, and how the server answers it. */
export interface PrivateApiState {
  bodies: unknown[];
  /** A refusal to answer with, or null for the new thread. */
  refusal: { status: number; code: string; message: string; details?: unknown } | null;
}

/** The id of the private thread a create answers. */
export const CREATED_ID = "private-new";

/**
 * `POST .../discussions/{DISCUSSION_ID}/private` keeping each body and answering the new thread
 * (or `refusal`), `GET /credentials/mine` answering `mine`, and the new thread's own page: its
 * detail, its events and its read marker, so opening it after the create is answered too.
 */
export function privateHandlers(mine: Credential[] = []) {
  const state: PrivateApiState = { bodies: [], refusal: null };
  const created = privateThread({ id: CREATED_ID, title: "A new private thread" });
  const createdPath = `/boards/${BOARD_ID}/discussions/${CREATED_ID}`;
  const handlers = [
    http.post(
      apiPath(`/boards/${BOARD_ID}/discussions/${DISCUSSION_ID}/private`),
      async ({ request }) => {
        state.bodies.push(await request.json());
        const refusal = state.refusal;
        if (refusal) {
          return failure(refusal.status, refusal.code, refusal.message, refusal.details);
        }
        return ok(created);
      },
    ),
    http.get(apiPath("/credentials/mine"), () => ok(mine)),
    http.get(apiPath(createdPath), () => ok(created)),
    http.get(apiPath(`${createdPath}/events/history`), () => ok({ items: [], total: 0 })),
    http.post(apiPath(`${createdPath}/read`), () =>
      ok({ discussion_id: CREATED_ID, actor_id: MEMBER.id, last_read_at: AT }),
    ),
  ];
  return { state, handlers };
}
