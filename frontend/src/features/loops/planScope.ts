import type { DocumentKind, Loop, LoopDocuments } from "@/lib/types";
import type { PlanScope } from "./loopUi";

/** The two documents of a scope: the technical version and the one for people. */
export const SCOPE_DOCUMENTS: Record<PlanScope, readonly [DocumentKind, DocumentKind]> = {
  analysis: ["analysis_ai", "analysis"],
  roadmap: ["roadmap_ai", "roadmap"],
};

/** What the open scope's documents say about it, read once the documents are on screen. */
export interface ScopeState {
  /** Either version has text. */
  hasText: boolean;
  /** The technical version has text: a rewrite for people starts from it. */
  hasTechnical: boolean;
  /** The scope's approval stands. */
  approved: boolean;
  /** Both versions have a current revision and neither needs regenerating: approvable. */
  current: boolean;
  /** A RoadMap's plan is on the Kanban, which a reset takes off. */
  planInForce: boolean;
}

/** The scope's state from the documents on screen. */
export function scopeState(
  scope: PlanScope,
  documents: LoopDocuments["documents"],
  loop: Pick<Loop, "plan">,
): ScopeState {
  const kinds = SCOPE_DOCUMENTS[scope];
  const [technicalKind] = kinds;
  return {
    hasText: kinds.some((kind) => Boolean(documents[kind].current_content?.trim())),
    hasTechnical: Boolean(documents[technicalKind].current_content?.trim()),
    approved: documents[scope].state === "approved",
    current: kinds.every((kind) => {
      const document = documents[kind];
      return document.current_revision_id !== null && document.state !== "stale";
    }),
    planInForce: scope === "roadmap" && loop.plan !== null,
  };
}

/**
 * Whether a person may decide on the scope now (approve or request changes): the runs list has
 * answered and no board agent is writing the version for people, which would replace the text the
 * decision binds to, and there is text to decide on. Approving also needs `current`.
 */
export function canDecideScope({
  isHuman,
  runsAnswered,
  writingForPeople,
  state,
}: {
  isHuman: boolean;
  runsAnswered: boolean;
  writingForPeople: boolean;
  state: ScopeState;
}): boolean {
  return isHuman && runsAnswered && !writingForPeople && state.hasText;
}
