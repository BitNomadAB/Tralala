import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useToast } from "@/components/ui/useToast";
import { api, ApiError } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import { LIST_REFRESH_MS } from "@/lib/refresh";
import type { ReferenceMaterial } from "@/lib/types";

export type ProposalDecision = "approve" | "reject";

/**
 * The boards whose reference material has a proposal waiting for the person, asked again every
 * 30 s while the tab is visible, as the dashboard's other rows are.
 */
export function useWaitingReferenceProposals() {
  return useQuery({
    queryKey: keys.referenceProposals,
    queryFn: () => api.listWaitingReferenceProposals(),
    refetchInterval: LIST_REFRESH_MS,
  });
}

/** What a refusal adds when the proposal was replaced or decided meanwhile (`409`). */
export const PROPOSAL_CLOSED_NOTE = "The page now shows the material as it stands.";

/**
 * A person's decision on the open proposal. Its answer is the material as it stands after it, so
 * the page shows the new current text (approve) or no proposal (reject) at once. A `409` (the
 * proposal was replaced or decided meanwhile) reads the material again. Either way the proposals
 * that wait across the boards are read again, so "Waits for you" drops the row. The refusal is
 * kept here, on the page, because the proposal it was about may be gone once the material is read
 * again.
 */
export function useProposalDecision(boardId: string) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const decide = useMutation({
    mutationFn: ({ revisionId, decision }: { revisionId: string; decision: ProposalDecision }) =>
      api.decideReferenceProposal(boardId, revisionId, decision),
    onSuccess: (answer, { decision }) => {
      queryClient.setQueryData<ReferenceMaterial>(keys.referenceMaterial(boardId), answer);
      void queryClient.invalidateQueries({ queryKey: keys.referenceProposals });
      toast.push({
        title: decision === "approve" ? "Proposal approved" : "Proposal rejected",
        variant: "success",
      });
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) {
        void queryClient.invalidateQueries({ queryKey: keys.referenceMaterial(boardId) });
        void queryClient.invalidateQueries({ queryKey: keys.referenceProposals });
      }
    },
  });
  const error = decide.error;
  const closed = error instanceof ApiError && error.status === 409;
  return {
    deciding: decide.isPending,
    decide: (revisionId: string, decision: ProposalDecision) => {
      decide.mutate({ revisionId, decision });
    },
    /** The refusal as a sentence, or null. */
    problem: error
      ? `${describeError(error, "The decision could not be recorded.")}${closed ? ` ${PROPOSAL_CLOSED_NOTE}` : ""}`
      : null,
  };
}
