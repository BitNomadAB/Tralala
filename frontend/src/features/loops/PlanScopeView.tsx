import { Placeholder, SkeletonCard, SkeletonLine } from "@/components/ui/placeholder";
import { describeError } from "@/lib/describeError";
import type { Loop, LoopDocuments, WorkflowMode } from "@/lib/types";
import { showsAnalysisBrief } from "./briefApproval";
import { LastRunStatus } from "./GenerationRunPanel";
import { KeptCandidate } from "./KeptCandidate";
import type { PlanScope } from "./loopUi";
import { PlanBusy } from "./PlanBusy";
import { PlanDocumentPanel } from "./PlanDocumentPanel";
import { canDecideScope, scopeState } from "./planScope";
import { approvalLine, approveRoadmapLabel, reviewPlan, ticketCount } from "./roadmapPlan";
import { RoadmapReview } from "./RoadmapReview";
import { ScopeReview } from "./ScopeReview";
import type { useGenerationRun } from "./useGenerationRun";
import type { usePlanReview } from "./usePlanReview";

type Generation = ReturnType<typeof useGenerationRun>;
type PlanReview = ReturnType<typeof usePlanReview>;

interface ScopeViewProps {
  scope: PlanScope;
  /** The documents, the runs list and the agents have answered, with data or an error. */
  ready: boolean;
  /** The analysis is shown in its version for AI. */
  technical: boolean;
  workflowMode?: WorkflowMode | undefined;
  loop: Loop;
  isHuman: boolean;
  readOnly: boolean;
  /** The Loop's documents as the query holds them: undefined before they came or when they failed. */
  loaded: LoopDocuments | undefined;
  /** Why the documents could not be read, once they failed. */
  error: Error | null;
  generation: Generation;
  planReview: PlanReview;
  generateDisabled: boolean;
  generateBusy: boolean;
  /** Moves the focus to Generate, where it goes after a reset or a regenerate. */
  focusGenerate: () => void;
}

/** The shapes of the scope's view while it loads: the last run, the document and its review. */
function ScopeShape() {
  return (
    <>
      <SkeletonLine className="w-1/2" />
      <SkeletonCard className="min-h-48" />
      <SkeletonLine className="h-9" />
      <div className="flex justify-end gap-2">
        <SkeletonLine className="h-9 w-36" />
        <SkeletonLine className="h-9 w-36" />
      </div>
    </>
  );
}

/**
 * The open Analysis or RoadMap below its switch: the last run, a kept result, the document and the
 * person's review. Until `ready` (the documents, the runs list and the agents have answered) one
 * Placeholder stands in for all of it, so the review's buttons are never drawn above a document that
 * comes later, and nothing is approved or sent back before the revisions it binds to are on screen.
 *
 * PlanBusy keeps its place in the tree whatever is shown, so its status region is on the page before
 * a lock begins: a run already in flight when the page opens shows the lock where the placeholder
 * was, never the document first.
 */
export function PlanScopeView(props: ScopeViewProps) {
  const { scope, ready, generation, generateDisabled } = props;
  const label = scope === "analysis" ? "analysis" : "RoadMap";
  const lock = ready ? generation.lock : null;
  return (
    <>
      {ready ? (
        <>
          <LastRunStatus
            scope={scope}
            lastRun={generation.lastRun}
            unread={generation.runsUnread}
          />
          <KeptCandidate
            run={generation.lastRun}
            scopeLabel={label}
            regenerateDisabled={generateDisabled}
            regenerateBusy={generation.generate.isPending}
            // The kept result goes once the new run is listed, so the focus moves to Generate.
            onRegenerate={() =>
              generation.generate.mutate(scope, { onSuccess: props.focusGenerate })
            }
          />
        </>
      ) : (
        <Placeholder what={`the ${label}`} className="mt-3">
          <ScopeShape />
        </Placeholder>
      )}
      <PlanBusy scope={scope} phase={lock} />
      {ready && !lock ? <ScopeDocuments {...props} label={label} /> : null}
    </>
  );
}

/** The document and its review, once the documents are on screen; their failure, if they failed. */
function ScopeDocuments({
  scope,
  technical,
  workflowMode = "strict",
  loop,
  isHuman,
  readOnly,
  loaded,
  error,
  generation,
  planReview,
  generateBusy,
  focusGenerate,
  label,
}: ScopeViewProps & { label: string }) {
  if (!loaded) {
    return (
      <p role="alert" className="mt-3 text-sm text-[var(--destructive)]">
        {describeError(error, "The planning documents could not be read.")}
      </p>
    );
  }
  const { documents, approvals } = loaded;
  const state = scopeState(scope, documents, loop);
  const canDecide = canDecideScope({
    isHuman,
    runsAnswered: generation.runsAnswered,
    writingForPeople: generation.writingForPeople,
    state,
  });
  const canApprove = canDecide && state.current;
  // An analysis brief carries "Approve analysis" at its end; the review below then leaves it out.
  const briefApproves =
    scope === "analysis" && !technical && showsAnalysisBrief(documents.analysis);
  const roadmapTickets = ticketCount(reviewPlan(documents.roadmap_ai.current_payload));
  const kind = technical ? "analysis_ai" : "analysis";
  const fasttrackPolicy =
    workflowMode === "fasttrack" ? (loop.execution_policy ?? "analysis_gate") : "gated";
  const analysisFasttrackNote =
    scope !== "analysis"
      ? undefined
      : fasttrackPolicy === "analysis_gate"
        ? "Fasttrack: approving this analysis publishes the next valid RoadMap automatically."
        : fasttrackPolicy === "autopilot"
          ? "Autopilot: a valid RoadMap publishes automatically from this analysis; stop rules still pause work."
          : undefined;
  const autopilotAnalysisReady =
    fasttrackPolicy === "autopilot" &&
    documents.analysis.state !== "empty" &&
    !documents.analysis.stale;
  return (
    <div className="mt-3 flex flex-col gap-4">
      {scope === "roadmap" ? (
        <RoadmapReview documents={documents} decision={approvals.roadmap} />
      ) : (
        <PlanDocumentPanel
          key={kind}
          kind={kind}
          document={documents[kind]}
          technical={kind === "analysis" ? documents.analysis_ai.current_payload : null}
          approval={
            kind === "analysis" && briefApproves
              ? {
                  revisionNumber: documents.analysis.current_revision_number,
                  technicalRevisionNumber: documents.analysis_ai.current_revision_number,
                  approved: state.approved,
                  disabled: readOnly || !canApprove,
                  pending: planReview.review.isPending,
                  fasttrackNote: analysisFasttrackNote,
                  onApprove: () => {
                    planReview.review.mutate({ scope, decision: "approved" });
                  },
                }
              : undefined
          }
          decision={approvals[scope]}
        />
      )}
      <ScopeReview
        scopeLabel={label}
        isHuman={isHuman}
        readOnly={readOnly}
        feedback={planReview.feedback}
        onFeedbackChange={planReview.setFeedback}
        // Reset is for the draft too, not only for an approval: a bad generation has to be
        // clearable before anyone signs it off. A RoadMap emptied while its plan stayed on the
        // Kanban still has that plan to take off.
        canReset={isHuman && !readOnly && (state.hasText || state.approved || state.planInForce)}
        confirmReset={planReview.confirmWithdraw}
        onConfirmResetChange={planReview.setConfirmWithdraw}
        resetPending={planReview.resetScope.isPending}
        onReset={() => planReview.resetScope.mutate(scope, { onSuccess: focusGenerate })}
        resetTickets={state.planInForce ? (loop.plan?.ticket_total ?? 0) : 0}
        canRequestChanges={canDecide}
        canReview={canApprove}
        approveInBrief={briefApproves}
        approved={state.approved}
        reviewPending={planReview.review.isPending}
        onDecision={(decision) => planReview.review.mutate({ scope, decision })}
        {...(scope === "analysis" && analysisFasttrackNote && !briefApproves
          ? { approveNote: analysisFasttrackNote }
          : {})}
        {...(scope === "roadmap"
          ? {
              approveLabel: approveRoadmapLabel(roadmapTickets),
              approveNote: approvalLine(documents.roadmap, roadmapTickets),
              // The feedback goes to the run that writes the RoadMap again.
              onRegenerate: () =>
                generation.generate.mutate(
                  { purpose: "roadmap", instructions: planReview.feedback.trim() },
                  { onSuccess: () => planReview.setFeedback("") },
                ),
              regenerateDisabled:
                readOnly || (documents.analysis.state !== "approved" && !autopilotAnalysisReady),
              regenerateBusy: generateBusy,
            }
          : {})}
      />
    </div>
  );
}
