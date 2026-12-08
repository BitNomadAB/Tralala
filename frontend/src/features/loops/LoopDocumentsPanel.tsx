import { useQueryClient } from "@tanstack/react-query";
import { useId, useMemo, useState } from "react";
import { answered } from "@/lib/answered";
import { generationAgents } from "@/lib/boardAgents";
import { keys, useAgents, useBoard, useLoopAgents, useLoopDocuments } from "@/lib/queries";
import type { Loop } from "@/lib/types";
import { GenerationRunAside, GenerationRunPanel } from "./GenerationRunPanel";
import { LoopPlanTabs } from "./LoopPlanTabs";
import { FOR_PEOPLE_PURPOSE, rewriteBlockedReason, type PlanScope, type PlanTab } from "./loopUi";
import { PlanInfoView } from "./PlanInfoView";
import { scopeState } from "./planScope";
import { PlanScopeView } from "./PlanScopeView";
import { useRunAnnouncement } from "./runStatus";
import { useFocusBack } from "./useFocusBack";
import { useGenerationRun } from "./useGenerationRun";
import { usePlanReview } from "./usePlanReview";

/**
 * The Loop's planning documents on the Plan tab: Info (with the Loop's work instruction and stop
 * list under it, `PlanInfoView`), Analysis and RoadMap with their generation controls, the run's
 * progress, the kept candidate and the person's review (`PlanScopeView`). `tab` is the open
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

  const planReview = usePlanReview({
    boardId,
    loop,
    documents: documentsQuery.data?.documents,
    invalidate,
  });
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

  const scope: PlanScope = tab === "analysis" ? "analysis" : "roadmap";
  const loaded = documentsQuery.data;
  // The scope's view waits for everything it decides on: the documents, the runs list (a run in
  // flight locks the document) and the agents the choice offers. One placeholder stands in for it.
  const scopeReady = answered(
    documentsQuery,
    { isPending: !generation.runsAnswered },
    agentsQuery,
    boardQuery,
    preferencesQuery,
  );
  const state = tab !== "info" && loaded ? scopeState(tab, loaded.documents, loop) : null;
  const { generating, visibleRun } = generation;
  const dismissRun = generating ? undefined : generation.dismissFailure;
  const generateBusy = generation.generate.isPending || generating;
  const generateDisabled = readOnly || generateBusy;
  // The Generate button is where the focus goes once a run panel is dismissed or a scope reset:
  // it is always there on a scope, and it starts what the person does next (WCAG 2.4.3).
  const generateId = useId();
  const focusGenerate = () => document.getElementById(generateId)?.focus();
  useFocusBack(Boolean(visibleRun), () => document.getElementById(generateId));
  // Once per page, though the run shows in two panels (one of them hidden by the breakpoint).
  useRunAnnouncement(scope, visibleRun);

  // A pending reset confirmation belongs to the document it was asked on, however the document
  // changed (its tab, or the header's next step). The Info tab's own question goes with its view.
  const [askedOn, setAskedOn] = useState(tab);
  if (askedOn !== tab) {
    setAskedOn(tab);
    setConfirmWithdraw(false);
  }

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
          controlsReady={scopeReady}
          onGenerate={(purpose) => generation.generate.mutate(purpose)}
          // Offered once the documents say whether there is a technical version to rewrite from.
          onRewrite={
            readOnly || tab === "info" || !scopeReady || !state
              ? undefined
              : () => generation.generate.mutate(FOR_PEOPLE_PURPOSE[tab])
          }
          rewriteBlocked={
            state
              ? rewriteBlockedReason({
                  approved: state.approved,
                  writing: generation.writingForPeople,
                  generating: generateDisabled,
                  hasTechnical: state.hasTechnical,
                })
              : null
          }
        />
        {/* Once, under the button that started the run; from 2xl the aside beside it shows it instead. */}
        {visibleRun ? (
          <GenerationRunPanel scope={scope} run={visibleRun} onDismiss={dismissRun} />
        ) : null}
        {tab === "info" ? (
          <div className="mt-3 flex flex-col gap-4">
            <PlanInfoView
              boardId={boardId}
              loop={loop}
              isHuman={isHuman}
              readOnly={readOnly}
              documents={documentsQuery}
              generation={generation}
              planReview={planReview}
            />
          </div>
        ) : (
          <PlanScopeView
            scope={scope}
            ready={scopeReady}
            technical={tab === "analysis" && technical}
            workflowMode={boardQuery.data?.workflow_mode ?? "strict"}
            loop={loop}
            isHuman={isHuman}
            readOnly={readOnly}
            loaded={loaded}
            error={documentsQuery.error}
            generation={generation}
            planReview={planReview}
            generateDisabled={generateDisabled}
            generateBusy={generateBusy}
            focusGenerate={focusGenerate}
          />
        )}
      </div>
      {visibleRun ? (
        <GenerationRunAside scope={scope} run={visibleRun} onDismiss={dismissRun} />
      ) : null}
    </div>
  );
}
