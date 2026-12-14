import type { ReferenceMaterial, ReferenceWritten, WaitingReferenceProposals } from "../types";
import { json, request } from "./client";

const materialPath = (boardId: string): string =>
  `/boards/${encodeURIComponent(boardId)}/reference-material`;

/**
 * A board's reference material. A signed-in person's save is current at once and names the
 * revision it was written over (`409 document_stale` when another one is current now); a text over
 * the limit is `422 reference_too_long`.
 */
export const referenceApi = {
  /** The boards in use whose material has a proposal waiting for a person, one row a board. */
  async listWaitingReferenceProposals(): Promise<WaitingReferenceProposals> {
    return json(await request<WaitingReferenceProposals>("/reference-material/proposals"));
  },

  async getReferenceMaterial(boardId: string): Promise<ReferenceMaterial> {
    return json(await request<ReferenceMaterial>(materialPath(boardId)));
  },

  async saveReferenceMaterial(
    boardId: string,
    content: string,
    expectedRevisionId: string | null,
  ): Promise<ReferenceWritten> {
    return json(
      await request<ReferenceWritten>(materialPath(boardId), {
        method: "PUT",
        body: { content, expected_revision_id: expectedRevisionId },
      }),
    );
  },

  /**
   * A person's decision on the open proposal `revisionId`: `approve` makes it current, `reject`
   * keeps the current text. A key is refused (`403 human_action_required`), and a proposal that
   * was replaced or decided meanwhile is `409 reference_proposal_closed`.
   */
  async decideReferenceProposal(
    boardId: string,
    revisionId: string,
    decision: "approve" | "reject",
  ): Promise<ReferenceMaterial> {
    return json(
      await request<ReferenceMaterial>(
        `${materialPath(boardId)}/${encodeURIComponent(revisionId)}/${decision}`,
        { method: "POST" },
      ),
    );
  },
};
