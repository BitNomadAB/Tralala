import { ArrowLeft } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { usePageTitle } from "@/app/usePageTitle";
import {
  Placeholder,
  QuietPlaceholder,
  SkeletonCrumbs,
  SkeletonLine,
  SkeletonRows,
} from "@/components/ui/placeholder";
import { Section } from "@/components/ui/section";
import { useOptionalAuth } from "@/features/auth/useAuth";
import { answered } from "@/lib/answered";
import { describeError } from "@/lib/describeError";
import { useBoard } from "@/lib/queries";
import type { ReferenceRevision } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";
import { ReferenceEditor, ReferencePreview, SECRET_WARNING } from "./ReferenceEditor";
import { ReferenceProposal } from "./ReferenceProposal";
import { useProposalDecision } from "./useProposalDecision";
import { useReferenceMaterial } from "./useReferenceDraft";

/** Which revision the agents get now, who wrote it and when; and who approved it, if anyone. */
export function RevisionLine({ revision }: { revision: ReferenceRevision | null }) {
  if (revision === null) {
    return (
      <p className="m-0 text-xs text-[var(--muted-foreground)]">
        No reference material yet. The agents get none.
      </p>
    );
  }
  const approved = revision.decided_by_name
    ? `, approved by ${revision.decided_by_name} ${formatDateTime(revision.decided_at)}`
    : "";
  return (
    <p className="m-0 text-xs text-[var(--muted-foreground)]">
      Version {revision.revision_number}, written by {revision.author_name}{" "}
      {formatDateTime(revision.created_at)}
      {approved}
    </p>
  );
}

/**
 * A board's reference material: the board's own guidance to every agent that works on it. A
 * signed-in person on a board in use writes it here beside its preview, and decides on a key's
 * proposal shown above it; anyone else reads the current text and the proposal.
 */
export function ReferenceMaterialPage() {
  const { boardId = "" } = useParams();
  const boardQuery = useBoard(boardId);
  usePageTitle({ page: "reference", board: boardQuery.data?.name });
  const auth = useOptionalAuth();
  const materialQuery = useReferenceMaterial(boardId);
  const material = materialQuery.data;
  const isPerson = auth?.actor?.type === "user";
  const active = boardQuery.data?.status === "active";
  const decision = useProposalDecision(boardId);

  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        {answered(boardQuery) ? (
          <Link
            to={`/boards/${boardId}`}
            className="inline-flex items-center gap-1 text-xs text-[var(--muted-foreground)] hover:underline"
          >
            <ArrowLeft size={13} /> {boardQuery.data?.name ?? "Board"}
          </Link>
        ) : (
          <QuietPlaceholder>
            <SkeletonCrumbs count={1} />
          </QuietPlaceholder>
        )}
        <h1 className="ml-1 text-lg font-semibold">Reference material</h1>
      </div>
      <p className="m-0 max-w-[75ch] text-sm text-[var(--muted-foreground)]">
        The board&apos;s own guidance to every agent that works on it: the analysis and RoadMap, the
        discussions and a coding agent&apos;s instructions all include it.
      </p>
      <p
        role="note"
        className="m-0 max-w-[75ch] rounded-lg border border-[var(--border)] bg-[var(--surface-2)] px-3 py-2 text-sm text-[var(--warning)]"
      >
        {SECRET_WARNING}
      </p>

      {!answered(materialQuery, boardQuery) ? (
        <Placeholder what="the reference material">
          <SkeletonLine className="h-3 w-48" />
          <SkeletonRows count={4} />
        </Placeholder>
      ) : materialQuery.error || !material ? (
        <p role="alert" className="text-sm text-[var(--destructive)]">
          {describeError(materialQuery.error, "Could not read the reference material.")}
        </p>
      ) : (
        <div className="flex flex-col gap-6">
          {decision.problem ? (
            <p role="alert" className="m-0 text-sm text-[var(--destructive)]">
              {decision.problem}
            </p>
          ) : null}
          {material.pending ? (
            <ReferenceProposal
              material={material}
              proposal={material.pending}
              canDecide={isPerson && active}
              deciding={decision.deciding}
              onDecide={decision.decide}
            />
          ) : null}
          <Section title="Current text" size="lg" level={2}>
            <div className="flex flex-col gap-3">
              <RevisionLine revision={material.current} />
              {isPerson && active ? (
                <ReferenceEditor boardId={boardId} material={material} />
              ) : (
                <>
                  <ReferencePreview
                    text={material.current?.content ?? ""}
                    label="Reference material"
                  />
                  <p className="m-0 text-xs text-[var(--muted-foreground)]">
                    {active
                      ? "A signed-in person writes the reference material."
                      : "The board is not in use, so its reference material is read-only."}
                  </p>
                </>
              )}
            </div>
          </Section>
        </div>
      )}
    </section>
  );
}
