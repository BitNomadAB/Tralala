import { http } from "msw";
import type { ReferenceMaterial, ReferenceRevision } from "@/lib/types";
import { apiPath, failure, ok } from "./envelope";

export const REFERENCE_MAX = 20000;
const NOW = "2026-12-14T10:00:00Z";

/** One revision; `extra` replaces any field. */
export function revision(
  number: number,
  content: string,
  extra: Partial<ReferenceRevision> = {},
): ReferenceRevision {
  return {
    id: `rev-${number}`,
    revision_number: number,
    content,
    content_hash: `hash-${number}`,
    status: "current",
    author_actor_id: "user-1",
    author_type: "user",
    author_name: "Ada Member",
    created_at: NOW,
    decided_by_name: null,
    decided_at: null,
    base_revision_id: null,
    ...extra,
  };
}

/** A key's proposal, as `propose_reference_material` stores one, over the revision `base`. */
export function proposal(
  number: number,
  content: string,
  base: string | null = null,
): ReferenceRevision {
  return revision(number, content, {
    status: "proposed",
    base_revision_id: base,
    author_actor_id: "agent-1",
    author_type: "agent",
    author_name: "Coding agent",
  });
}

interface Write {
  content: string;
  expected_revision_id: string | null;
}

/**
 * One board's reference material, kept as the server keeps it (`services/board_reference.py`): a
 * person's PUT is current at once, but only over the revision it names (`409 document_stale`
 * otherwise) and within the limit (`422 reference_too_long`); approving or rejecting names the
 * open proposal (`409 reference_proposal_closed` for any other), and approving it needs the text it
 * was written over to be current still (`409 reference_changed`). `state.writes` are the bodies the
 * PUT took, `state.decisions` the decisions in order.
 */
export function referenceHandlers(
  options: { current?: ReferenceRevision | null; pending?: ReferenceRevision | null } = {},
) {
  const state = {
    current: options.current ?? null,
    pending: options.pending ?? null,
    next: 10,
    writes: [] as Write[],
    decisions: [] as string[],
  };
  const material = (boardId: string): ReferenceMaterial => ({
    board_id: boardId,
    current: state.current,
    pending: state.pending,
    max_characters: REFERENCE_MAX,
  });
  const path = "/boards/:boardId/reference-material";
  const handlers = [
    http.get(apiPath(path), ({ params }) => ok(material(String(params.boardId)))),
    http.put(apiPath(path), async ({ params, request }) => {
      const body = (await request.json()) as Write;
      state.writes.push(body);
      if (body.expected_revision_id !== (state.current?.id ?? null)) {
        return failure(409, "document_stale", "The reference material changed since it was loaded");
      }
      if (Array.from(body.content).length > REFERENCE_MAX) {
        return failure(422, "reference_too_long", "The reference material is too long");
      }
      state.next += 1;
      state.current = revision(state.next, body.content);
      return ok({ ...material(String(params.boardId)), written: state.current });
    }),
    http.post(apiPath(`${path}/:revisionId/:decision`), ({ params }) => {
      const decision = String(params.decision);
      state.decisions.push(`${decision} ${String(params.revisionId)}`);
      if (state.pending === null || state.pending.id !== params.revisionId) {
        return failure(
          409,
          "reference_proposal_closed",
          "This proposal is no longer open: it was replaced or decided",
        );
      }
      const base = state.pending.base_revision_id;
      if (decision === "approve" && base !== null && base !== (state.current?.id ?? null)) {
        return failure(
          409,
          "reference_changed",
          "The reference material changed after this proposal was written, so approving it would replace a newer text.",
        );
      }
      if (decision === "approve") {
        state.current = {
          ...state.pending,
          status: "current",
          decided_by_name: "Ada Member",
          decided_at: NOW,
        };
      }
      state.pending = null;
      return ok(material(String(params.boardId)));
    }),
  ];
  return { state, handlers };
}
