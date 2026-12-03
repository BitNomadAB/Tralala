import { useQueryClient } from "@tanstack/react-query";
import { useId, useMemo, useState } from "react";
import { generationAgents } from "@/lib/boardAgents";
import { keys, useAgents, useBoard, useLoopAgents, useLoopDocuments } from "@/lib/queries";
import type { DocumentKind, Loop } from "@/lib/types";
import { showsAnalysisBrief } from "./briefApproval";
import { GenerationRunAside, GenerationRunPanel, LastRunStatus } from "./GenerationRunPanel";
import { InfoEditor } from "./InfoEditor";
import { InfoSaveGuard } from "./InfoSaveGuard";
import { KeptCandidate } from "./KeptCandidate";
import { LoopPlanTabs } from "./LoopPlanTabs";
import { LoopStops } from "./LoopStops";
import { FOR_PEOPLE_PURPOSE, rewriteBlockedReason, type PlanScope, type PlanTab } from "./loopUi";
import { LoopWorkInstruction } from "./LoopWorkInstruction";
import { PlanBusy } from "./PlanBusy";
import { PlanDocumentPanel } from "./PlanDocumentPanel";
import { approvalLine, approveRoadmapLabel, reviewPlan, ticketCount } from "./roadmapPlan";
import { RoadmapReview } from "./RoadmapReview";
import { useRunAnnouncement } from "./runStatus";
import { ScopeReview } from "./ScopeReview";
import { useFocusBack } from "./useFocusBack";
import { useGenerationRun } from "./useGenerationRun";
import { usePlanReview } from "./usePlanReview";

/**
 * The Loop's planning documents on the Plan tab: Info (with the Loop's stop list under it), Analysis
 * and RoadMap with their generation controls, the run's progress, the kept candidate and the
 * person's review. `tab` is the open
 * document, which the page keeps in the URL (`?doc=`).
 */
export function LoopDocumentsPanel({
  boardId,
  loop,
  tab,
  onTabChange,
  isHuman,
  readOnly,
  onChanged,
}: {
  boardId: string;
  loop: Loop;
  tab: PlanTab;
  onTabChange: (tab: PlanTab) => void;
  isHuman: boolean;
  readOnly: boolean;
  onChanged: () => void;
}) {
  const [technical, setTechnical] = useState(false);
  const [agentId, setAgentId] = useState("");
  const queryClient = useQueryClient();
  const documentsQuery = useLoopDocuments(boardId, loop.id);
  const documents = documentsQuery.data?.documents;
  const boardQuery = useBoard(boardId);
  const agentsQuery = useAgents();
  const candidates = useMemo(
    () => generationAgents(agentsQuery.data ?? [], boardQuery.data?.agent_ids),
    [agentsQuery.data, boardQuery.data?.agent_ids],
  );
  const preferencesQuery = useLoopAgents(boardId, loop.id);
  const savedAgentId =
    tab === "analysis"
      ? preferencesQuery.data?.analysis_agent_id
      : tab === "roadmap"
        ? preferencesQuery.data?.roadmap_agent_id
        : null;
  const savedAgentName = candidates.agents.find((agent) => agent.id === savedAgentId)?.name;

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: keys.loopDocuments(boardId, loop.id) });
    void queryClient.invalidateQueries({ queryKey: keys.generationRuns(boardId, loop.id) });
    onChanged();
  };

  const planReview = usePlanReview({ boardId, loop, documents, invalidate });
  const { setConfirmWithdraw } = planReview;
  const generation = useGenerationRun({
    boardId,
    loopId: loop.id,
    tab,
    agentId,
    documentsAt: Math.max(documentsQuery.dataUpdatedAt, documentsQuery.errorUpdatedAt),
    invalidate,
    onStarted: () => setConfirmWithdraw(false),
  });

  // The RoadMap is reviewed through RoadmapReview, which has its own For you | Raw text.
  const visible = useMemo(() => {
    if (tab === "info") return ["info"] as DocumentKind[];
    if (tab === "analysis") return [technical ? "analysis_ai" : "analysis"] as DocumentKind[];
    return [] as DocumentKind[];
  }, [tab, technical]);
  const roadmapTickets = ticketCount(reviewPlan(documents?.roadmap_ai.current_payload));

  const scopeDocuments =
    tab === "analysis" ? ["analysis_ai", "analysis"] : ["roadmap_ai", "roadmap"];
  const scopeHasText = scopeDocuments.some((kind) =>
    Boolean(documents?.[kind as DocumentKind]?.current_content?.trim()),
  );
  const approvedForScope =
    tab === "analysis"
      ? documents?.analysis.state === "approved"
      : documents?.roadmap.state === "approved";
  // Reset is for the draft too, not only for an approval: a bad generation has to be clearable before
  // anyone signs it off.
  // A RoadMap emptied while its plan stayed on the Kanban still has that plan to take off.
  const planInForce = tab === "roadmap" && loop.plan !== null;
  const canResetScope = isHuman && !readOnly && (scopeHasText || approvedForScope || planInForce);
  // The text a person would approve is about to be replaced by the brief written for them. Until the
  // runs list has answered nobody knows whether that is so, and an approval then could be refused.
  const writingForPeople = generation.writingForPeople;
  const canReviewScope =
    isHuman &&
    generation.runsAnswered &&
    !writingForPeople &&
    scopeHasText &&
    scopeDocuments.every((kind) => {
      const document = documents?.[kind as DocumentKind];
      return document?.current_revision_id && document.state !== "stale";
    });
  const scope: PlanScope = tab === "analysis" ? "analysis" : "roadmap";
  const scopeLabel = tab === "analysis" ? "analysis" : "RoadMap";
  // Until both versions are written the document and its review give way to PlanBusy, which says
  // which run is on: the text for AI cannot be approved, and the brief for people replaces it.
  const { lock } = generation;
  // An analysis brief carries "Approve analysis" at its end; the review below then leaves it out.
  const briefApproves =
    tab === "analysis" && !technical && !!documents && showsAnalysisBrief(documents.analysis);
  const { generating, visibleRun, activeRunId } = generation;
  const dismissRun = generating ? undefined : generation.dismissFailure;
  const generateBusy = generation.generate.isPending || generating;
  const generateDisabled = readOnly || generateBusy;
  // The Generate button is where the focus goes once a run panel is dismissed or a scope reset:
  // it is always there on a scope, and it starts what the person does next (WCAG 2.4.3).
  const generateId = useId();
  const generateButton = () => document.getElementById(generateId);
  useFocusBack(Boolean(visibleRun), generateButton);
  // Once per page, though the run shows in two panels (one of them hidden by the breakpoint).
  useRunAnnouncement(scope, visibleRun);

  // A save while a run is in flight asks first; the question goes away by itself once the run ends,
  // so a later run cannot bring back a question nobody asked again.
  const [confirmInfoSave, setConfirmInfoSave] = useState(false);
  if (confirmInfoSave && activeRunId === null) setConfirmInfoSave(false);
  // A pending reset or save confirmation belongs to the document it was asked on, however the
  // document changed (its tab, or the header's next step).
  const [askedOn, setAskedOn] = useState(tab);
  if (askedOn !== tab) {
    setAskedOn(tab);
    setConfirmWithdraw(false);
    setConfirmInfoSave(false);
  }
  const saveInfoNow = () => {
    setConfirmInfoSave(false);
    planReview.saveInfo.mutate();
  };
  const requestInfoSave = () => {
    if (activeRunId === null) saveInfoNow();
    else setConfirmInfoSave(true);
  };
  const cancelRunThenSave = () => {
    if (activeRunId === null) saveInfoNow();
    else generation.cancelRun.mutate(activeRunId, { onSuccess: saveInfoNow });
  };

  return (
    <div className="grid gap-6 2xl:grid-cols-[minmax(0,1fr)_15rem]">
      <div className="min-w-0">
        <LoopPlanTabs
          tab={tab}
          onTabChange={onTabChange}
          technical={tab === "analysis" && technical}
          onToggleTechnical={() => setTechnical((value) => !value)}
          agentId={agentId}
          onAgentChange={setAgentId}
          generateId={generateId}
          candidates={candidates}
          savedAgentName={savedAgentName}
          agentLocked={readOnly || generation.following}
          generating={generating}
          generateDisabled={generateDisabled}
          generateBusy={generateBusy}
          onGenerate={(purpose) => generation.generate.mutate(purpose)}
          onRewrite={
            readOnly || tab === "info"
              ? undefined
              : () => generation.generate.mutate(FOR_PEOPLE_PURPOSE[tab])
          }
          rewriteBlocked={rewriteBlockedReason({
            approved: approvedForScope,
            writing: writingForPeople,
            generating: generateDisabled,
            hasTechnical: Boolean(
              documents?.[tab === "roadmap" ? "roadmap_ai" : "analysis_ai"].current_content?.trim(),
            ),
          })}
        />
        {/* Once, under the button that started the run; from 2xl the aside beside it shows it instead. */}
        {visibleRun ? (
          <GenerationRunPanel scope={scope} run={visibleRun} onDismiss={dismissRun} />
        ) : null}
        {tab !== "info" ? (
          <>
            <LastRunStatus
              scope={tab}
              lastRun={generation.lastRun}
              loading={generation.lastRunLoading}
            />
            <KeptCandidate
              run={generation.lastRun}
              scopeLabel={scopeLabel}
              regenerateDisabled={generateDisabled}
              regenerateBusy={generation.generate.isPending}
              // The kept result goes once the new run is listed, so the focus moves to Generate.
              onRegenerate={() =>
                generation.generate.mutate(scope, { onSuccess: () => generateButton()?.focus() })
              }
            />
          </>
        ) : null}

        {tab !== "info" ? <PlanBusy scope={scope} phase={lock} /> : null}
        <div className="mt-3 flex flex-col gap-4">
          {tab === "roadmap" && documents && !lock ? (
            <RoadmapReview
              documents={documents}
              decision={documentsQuery.data?.approvals.roadmap}
            />
          ) : null}
          {visible.map((kind) => {
            const document = documents?.[kind];
            if (!document || lock) return null;
            const technical = kind === "analysis" ? documents.analysis_ai.current_payload : null;
            const approval =
              kind === "analysis" && briefApproves
                ? {
                    revisionNumber: document.current_revision_number,
                    technicalRevisionNumber: documents.analysis_ai.current_revision_number,
                    approved: approvedForScope,
                    disabled: readOnly || !canReviewScope,
                    pending: planReview.review.isPending,
                    onApprove: () => {
                      planReview.review.mutate({ scope, decision: "approved" });
                    },
                  }
                : undefined;
            return (
              <PlanDocumentPanel
                key={kind}
                kind={kind}
                document={document}
                technical={technical}
                approval={approval}
                decision={documentsQuery.data?.approvals[scope]}
              />
            );
          })}

          {tab === "info" ? (
            <>
              <InfoEditor
                value={planReview.infoDraft ?? documents?.info.current_content ?? ""}
                onChange={planReview.changeInfo}
                loading={!documents}
                isHuman={isHuman}
                readOnly={readOnly}
                saving={planReview.saveInfo.isPending}
                changed={planReview.infoDraft !== null}
                onSave={requestInfoSave}
                saveGuard={
                  confirmInfoSave && activeRunId !== null ? (
                    <InfoSaveGuard
                      pending={generation.cancelRun.isPending || planReview.saveInfo.isPending}
                      onCancelRunFirst={cancelRunThenSave}
                      onSaveAnyway={saveInfoNow}
                      onBack={() => setConfirmInfoSave(false)}
                    />
                  ) : undefined
                }
              />
              <LoopWorkInstruction
                boardId={boardId}
                loopId={loop.id}
                canEdit={isHuman && !readOnly}
              />
              <LoopStops boardId={boardId} loopId={loop.id} canEdit={isHuman && !readOnly} />
            </>
          ) : lock ? null : (
            <ScopeReview
              scopeLabel={scopeLabel}
              isHuman={isHuman}
              readOnly={readOnly}
              feedback={planReview.feedback}
              onFeedbackChange={planReview.setFeedback}
              canReset={canResetScope}
              confirmReset={planReview.confirmWithdraw}
              onConfirmResetChange={setConfirmWithdraw}
              resetPending={planReview.resetScope.isPending}
              onReset={() =>
                planReview.resetScope.mutate(scope, { onSuccess: () => generateButton()?.focus() })
              }
              resetTickets={planInForce ? (loop.plan?.ticket_total ?? 0) : 0}
              canReview={canReviewScope}
              approveInBrief={briefApproves}
              approved={approvedForScope}
              reviewPending={planReview.review.isPending}
              onDecision={(decision) => planReview.review.mutate({ scope, decision })}
              {...(tab === "roadmap"
                ? {
                    approveLabel: approveRoadmapLabel(roadmapTickets),
                    approveNote: approvalLine(documents?.roadmap, roadmapTickets),
                    // The feedback goes to the run that writes the RoadMap again.
                    onRegenerate: () =>
                      generation.generate.mutate(
                        { purpose: "roadmap", instructions: planReview.feedback.trim() },
                        { onSuccess: () => planReview.setFeedback("") },
                      ),
                    regenerateDisabled: readOnly || documents?.analysis.state !== "approved",
                    regenerateBusy: generateBusy,
                  }
                : {})}
            />
          )}
        </div>
      </div>
      {visibleRun ? (
        <GenerationRunAside scope={scope} run={visibleRun} onDismiss={dismissRun} />
      ) : null}
    </div>
  );
}
