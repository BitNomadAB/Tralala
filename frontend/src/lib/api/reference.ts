import type { ReferenceMaterial, ReferenceWritten } from "../types";
import { json, request } from "./client";

const materialPath = (boardId: string): string =>
  `/boards/${encodeURIComponent(boardId)}/reference-material`;

/**
 * A board's reference material. A signed-in person's save is current at once and names the
 * revision it was written over (`409 document_stale` when another one is current now); a text over
 * the limit is `422 reference_too_long`.
 */
export const referenceApi = {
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
};
