import { HeldButton } from "@/components/ui/held-button";
import { Section } from "@/components/ui/section";
import type { ReferenceMaterial, ReferenceRevision } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";
import { ReferencePreview } from "./ReferenceEditor";
import type { ProposalDecision } from "./useProposalDecision";

/**
 * A key's proposal for the reference material, which changes nothing the agents get until a person
 * approves it: the current text and the proposal side by side, both rendered, with who proposed it
 * and when. A signed-in person on a board in use approves it (it becomes the current text) or
 * rejects it (the current text stays); the decision names the proposal's revision.
 */
export function ReferenceProposal({
  material,
  proposal,
  canDecide,
  deciding,
  onDecide,
}: {
  material: ReferenceMaterial;
  proposal: ReferenceRevision;
  /** A signed-in person on a board in use. */
  canDecide: boolean;
  deciding: boolean;
  onDecide: (revisionId: string, decision: ProposalDecision) => void;
}) {
  return (
    <Section title="Proposal waiting for a decision" size="lg" level={2}>
      <div className="flex flex-col gap-3">
        <p className="m-0 text-xs text-[var(--muted-foreground)]">
          Version {proposal.revision_number}, proposed by {proposal.author_name}{" "}
          {formatDateTime(proposal.created_at)}. The agents get it only once a person approves it.
        </p>
        <div className="grid gap-3 md:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <span className="text-sm font-medium" aria-hidden="true">
              Now
            </span>
            <ReferencePreview text={material.current?.content ?? ""} label="Text now" />
          </div>
          <div className="flex flex-col gap-1.5">
            <span className="text-sm font-medium" aria-hidden="true">
              Proposed
            </span>
            <ReferencePreview text={proposal.content} label="Proposed text" />
          </div>
        </div>
        {canDecide ? (
          <div className="flex flex-wrap items-center gap-2">
            <HeldButton held={deciding} onClick={() => onDecide(proposal.id, "approve")}>
              Approve
            </HeldButton>
            <HeldButton
              variant="secondary"
              held={deciding}
              onClick={() => onDecide(proposal.id, "reject")}
            >
              Reject
            </HeldButton>
          </div>
        ) : (
          <p className="m-0 text-xs text-[var(--muted-foreground)]">
            A signed-in person approves or rejects a proposal on a board in use.
          </p>
        )}
      </div>
    </Section>
  );
}
