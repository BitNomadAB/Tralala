import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useToast } from "@/components/ui/useToast";
import { ApiError, api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import type {
  DocumentKind,
  Loop,
  LoopDocuments,
  PlanReviewDecision,
  PlanReviewInput,
} from "@/lib/types";
import type { PlanScope } from "./loopUi";

/** The revisions a review of each scope binds to: what the decision was taken on. */
const REVIEWED_KINDS: Record<PlanScope, readonly DocumentKind[]> = {
  analysis: ["info", "analysis_ai", "analysis"],
  roadmap: ["info", "analysis_ai", "analysis", "roadmap_ai", "roadmap"],
};

/** Said when a save of Info is refused because someone else saved Info since the draft began. */
export const INFO_STALE_TITLE = "Info changed since you started writing";
export const INFO_STALE_TEXT =
  "Nothing was saved. Your text is still in the field and the latest Info is shown above it; save again to replace it with yours.";

/** The revision a `document_stale` refusal names as current: an id, null for none, else undefined. */
function currentRevision(details: unknown): string | null | undefined {
  if (typeof details !== "object" || details === null || !("current_revision_id" in details)) {
    return undefined;
  }
  const current = details.current_revision_id;
  return typeof current === "string" || current === null ? current : undefined;
}

/**
 * The human side of the planning documents: the Info draft, the review feedback, the reset
 * confirmation and the three mutations that record them. The Info draft remembers the revision it
 * started from (at its first change) and is saved over that one, so a revision someone else saved
 * meanwhile is refused (`document_stale`) instead of overwritten, also after "Show the latest" read
 * it. The refusal keeps the draft, reads the latest Info and moves the draft onto it, so the next
 * save is the person's choice to replace what they now see. A save's answer is the Loop's
 * documents with the revision it wrote, and it goes into the documents' query at once, so a draft
 * begun before they are read again starts from that revision, not from the one the save replaced.
 */
export function usePlanReview({
  boardId,
  loop,
  documents,
  invalidate,
}: {
  boardId: string;
  loop: Loop;
  documents: LoopDocuments["documents"] | undefined;
  invalidate: () => void;
}) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [infoDraft, setInfoDraft] = useState<string | null>(null);
  const [infoBase, setInfoBase] = useState<string | null>(null);
  const [feedback, setFeedback] = useState("");
  const [confirmWithdraw, setConfirmWithdraw] = useState(false);

  const saveInfo = useMutation({
    mutationFn: () =>
      api.saveInfo(boardId, loop.id, {
        content: infoDraft ?? "",
        expected_revision_id: infoBase,
      }),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.loopDocuments(boardId, loop.id), saved);
      setInfoDraft(null);
      setInfoBase(null);
      invalidate();
      toast.push({ title: "Info saved as a new revision", variant: "success" });
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === "document_stale") {
        const current = currentRevision(error.details);
        if (current !== undefined) setInfoBase(current);
        invalidate();
        toast.push({ title: INFO_STALE_TITLE, description: INFO_STALE_TEXT, variant: "error" });
        return;
      }
      toast.push({
        title: "Could not save Info",
        description: describeError(error),
        variant: "error",
      });
    },
  });

  const review = useMutation({
    mutationFn: (args: { scope: PlanScope; decision: PlanReviewDecision }) => {
      // A decision binds to the revisions on screen (rule 11a): without them it would bind to
      // whatever the server holds, so none is sent. The review is not drawn before they came.
      if (!documents) {
        return Promise.reject(new Error("The planning documents have not been read yet."));
      }
      const revisions: Record<string, string> = {};
      REVIEWED_KINDS[args.scope].forEach((kind) => {
        const revision = documents[kind].current_revision_id;
        if (revision) revisions[kind] = revision;
      });
      const payload: PlanReviewInput = {
        decision: args.decision,
        version: loop.version,
        revisions,
        feedback,
      };
      return args.scope === "analysis"
        ? api.reviewAnalysis(boardId, loop.id, payload)
        : api.reviewRoadmap(boardId, loop.id, payload);
    },
    onSuccess: () => {
      setFeedback("");
      invalidate();
      toast.push({ title: "Decision recorded", variant: "success" });
    },
    onError: (error) => {
      toast.push({
        title: "Could not record the decision",
        description: describeError(error),
        variant: "error",
      });
    },
  });

  const resetScope = useMutation({
    mutationFn: (scope: PlanScope) =>
      api.resetScope(boardId, loop.id, { scope, version: loop.version }),
    onSuccess: (_reset, scope) => {
      setConfirmWithdraw(false);
      setFeedback("");
      invalidate();
      // The toast is read out, so it names what was reset.
      toast.push({
        title: scope === "analysis" ? "Analysis reset" : "RoadMap reset",
        description: "The document is cleared, so it has to be generated again.",
        variant: "success",
      });
    },
    onError: (error) => {
      toast.push({
        title: "Could not reset the scope",
        description: describeError(error),
        variant: "error",
      });
    },
  });

  /** A change of the Info field; the first one of a draft remembers the revision on screen. */
  const changeInfo = (value: string) => {
    if (infoDraft === null) setInfoBase(documents?.info.current_revision_id ?? null);
    setInfoDraft(value);
  };

  return {
    infoDraft,
    changeInfo,
    feedback,
    setFeedback,
    confirmWithdraw,
    setConfirmWithdraw,
    saveInfo,
    review,
    resetScope,
  };
}
