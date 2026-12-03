import { useState } from "react";
import { SkeletonCard, SkeletonLine, WhenAnswered } from "@/components/ui/placeholder";
import { describeError } from "@/lib/describeError";
import { useLoopStops, useLoopWorkInstruction, useWorkInstructions } from "@/lib/queries";
import type { Loop, LoopDocuments } from "@/lib/types";
import { InfoEditor } from "./InfoEditor";
import { InfoSaveGuard } from "./InfoSaveGuard";
import { LoopStops } from "./LoopStops";
import { LoopWorkInstruction } from "./LoopWorkInstruction";
import { PlanDocumentPanel } from "./PlanDocumentPanel";
import type { useGenerationRun } from "./useGenerationRun";
import type { usePlanReview } from "./usePlanReview";

/** The shapes of the Info tab while it loads: Info, its editor, the work instruction and stops. */
function InfoShape() {
  return (
    <>
      <SkeletonCard />
      <SkeletonLine className="w-1/3" />
      <SkeletonLine className="h-40" />
      <SkeletonLine className="ml-auto h-9 w-44" />
      <SkeletonCard />
      <SkeletonCard />
    </>
  );
}

/**
 * The Info tab: the current Info, the editor that saves a new revision, the Loop's work instruction
 * and its stops. They load together, so one Placeholder stands in for all four until the documents,
 * the runs list, the work instruction (with the person's saved ones they choose from) and the stops
 * have answered: the field takes no text before the revision a draft is written over is known, and
 * a save asks about a run in flight only once the runs list has said whether one is.
 */
export function PlanInfoView({
  boardId,
  loop,
  isHuman,
  readOnly,
  documents,
  generation,
  planReview,
}: {
  boardId: string;
  loop: Loop;
  isHuman: boolean;
  readOnly: boolean;
  /** The Loop's documents query. */
  documents: { data: LoopDocuments | undefined; error: Error | null; isPending: boolean };
  generation: ReturnType<typeof useGenerationRun>;
  planReview: ReturnType<typeof usePlanReview>;
}) {
  const canEdit = isHuman && !readOnly;
  const stops = useLoopStops(boardId, loop.id);
  const instruction = useLoopWorkInstruction(boardId, loop.id);
  const savedInstructions = useWorkInstructions(canEdit);
  // A query switched off stays pending, so the saved instructions count only where they are read.
  const queries = [
    documents,
    { isPending: !generation.runsAnswered },
    stops,
    instruction,
    ...(canEdit ? [savedInstructions] : []),
  ];

  // A save while a run is in flight asks first; the question goes away by itself once the run ends,
  // so a later run cannot bring back a question nobody asked again.
  const [confirmSave, setConfirmSave] = useState(false);
  const { activeRunId } = generation;
  if (confirmSave && activeRunId === null) setConfirmSave(false);
  const saveNow = () => {
    setConfirmSave(false);
    planReview.saveInfo.mutate();
  };
  const requestSave = () => {
    // Before the runs list has answered no run is known to be in flight, which is not the same as
    // none being in flight, so nothing is saved without the question.
    if (!generation.runsAnswered) return;
    if (activeRunId === null) saveNow();
    else setConfirmSave(true);
  };
  const cancelRunThenSave = () => {
    if (activeRunId === null) saveNow();
    else generation.cancelRun.mutate(activeRunId, { onSuccess: saveNow });
  };

  return (
    <WhenAnswered queries={queries} what="Info" shape={<InfoShape />}>
      {() => (
        <>
          {documents.data ? (
            <>
              <PlanDocumentPanel kind="info" document={documents.data.documents.info} />
              <InfoEditor
                value={planReview.infoDraft ?? documents.data.documents.info.current_content ?? ""}
                onChange={planReview.changeInfo}
                isHuman={isHuman}
                readOnly={readOnly}
                saving={planReview.saveInfo.isPending}
                changed={planReview.infoDraft !== null}
                onSave={requestSave}
                saveGuard={
                  confirmSave && activeRunId !== null ? (
                    <InfoSaveGuard
                      pending={generation.cancelRun.isPending || planReview.saveInfo.isPending}
                      onCancelRunFirst={cancelRunThenSave}
                      onSaveAnyway={saveNow}
                      onBack={() => setConfirmSave(false)}
                    />
                  ) : undefined
                }
              />
            </>
          ) : (
            <p role="alert" className="text-sm text-[var(--destructive)]">
              {describeError(documents.error, "The planning documents could not be read.")}
            </p>
          )}
          <LoopWorkInstruction boardId={boardId} loopId={loop.id} canEdit={canEdit} />
          <LoopStops boardId={boardId} loopId={loop.id} canEdit={canEdit} />
        </>
      )}
    </WhenAnswered>
  );
}
