import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { HeldButton } from "@/components/ui/held-button";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { WhenAnswered } from "@/components/ui/placeholder";
import { useToast } from "@/components/ui/useToast";
import { decidedByText } from "@/features/history/askedThrough";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys, useLoopDocuments, useQaCycle } from "@/lib/queries";
import { ClosingShape } from "./ClosingShape";
import { FasttrackCloseSection } from "./FasttrackCloseSection";
import { LoopCloseDialog, type CompletionDialogProps } from "./LoopCloseDialog";
import { OpenDelivery } from "./OpenDelivery";
import { PocUnanswered } from "./PocUnanswered";
import { QaDecision } from "./QaDecision";
import { UnplannedWarning } from "./Unplanned";
import { useClosingFacts } from "./useClosingFacts";
import { useUnfinishedChoice } from "./useUnfinishedChoice";

type QaStatus = "not_tested" | "tested_with_issues" | "passed";

/**
 * The dialog that completes a Loop: for a Loop without a plan the one decision that closes it
 * (`LoopCloseDialog`), else the acceptance of the implementation and the QA below. Its body waits,
 * under one placeholder, for everything it decides on and warns about: the readiness, the POC
 * decisions not answered, who accepted the implementation and, in QA, the QA cycle. So Accept and
 * the QA decision are never offered on what has not come, and no warning comes in above them later.
 */
export function LoopCompletionDialog(props: CompletionDialogProps) {
  return props.loop.without_plan ? (
    <LoopCloseDialog {...props} />
  ) : (
    <PlannedCompletionDialog {...props} />
  );
}

function PlannedCompletionDialog({
  boardId,
  loop,
  workflowMode = "strict",
  open,
  isHuman,
  onClose,
  onChanged,
}: CompletionDialogProps) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [qaStatus, setQaStatus] = useState<QaStatus>("not_tested");
  const [scope, setScope] = useState("");
  const [results, setResults] = useState("");
  const [note, setNote] = useState("");
  const [acceptOpenPoc, setAcceptOpenPoc] = useState(true);
  // Delivery Tickets that are not done hold the acceptance up until the person accepts without the
  // ones shown; the choice lapses when the list changes.
  const facts = useClosingFacts(boardId, loop.id);
  const { unfinished } = facts;
  // Who accepted the implementation and how, once someone has.
  const documents = useLoopDocuments(boardId, loop.id);
  const accepted = decidedByText(documents.data?.approvals.implementation);
  // A query switched off stays pending, so the cycle is waited for only where there is one.
  const cycle = useQaCycle(boardId, loop.id, loop.qa !== null);
  const queries = [...facts.queries, documents, ...(loop.qa ? [cycle] : [])];
  const choice = useUnfinishedChoice(unfinished);
  const heldByUnfinished = isHuman && unfinished.length > 0 && !choice.accepted;
  const unfinishedId = useId();
  const isFasttrackQuickClose = workflowMode === "fasttrack" && loop.qa === null;

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: keys.qa(boardId, loop.id) });
    void queryClient.invalidateQueries({ queryKey: keys.loop(boardId, loop.id) });
    void queryClient.invalidateQueries({ queryKey: keys.readiness(boardId, loop.id) });
    void queryClient.invalidateQueries({ queryKey: keys.pocDecisions(boardId, loop.id) });
    void queryClient.invalidateQueries({ queryKey: keys.loopSummaries(boardId) });
    void queryClient.invalidateQueries({ queryKey: keys.history(boardId, {}) });
    onChanged();
  };

  const accept = useMutation({
    mutationFn: (override?: "fasttrack_verified" | "not_tested") => {
      const effectiveStatus = override ?? qaStatus;
      return api.acceptImplementation(boardId, loop.id, {
        version: loop.version,
        accepted: true,
        qa_status: effectiveStatus,
        attestation:
          effectiveStatus === "passed" ? { scope, results, environment: "", evidence: note } : {},
        note,
        ...(effectiveStatus === "fasttrack_verified" && acceptOpenPoc && facts.openPocDecisions > 0
          ? { accept_open_poc_decisions: true }
          : {}),
        ...choice.fields,
      });
    },
    onSuccess: (_data, override) => {
      invalidate();
      toast.push({
        title: override === "fasttrack_verified" ? "Loop closed" : "Implementation accepted",
        variant: "success",
      });
    },
    onError: (error) => {
      // A refusal for Tickets this dialog did not know were open, or for a list that changed since
      // the person chose (`409 unfinished_changed`), shows the current list.
      void queryClient.invalidateQueries({ queryKey: keys.readiness(boardId, loop.id) });
      toast.push({
        title: "Could not accept",
        description: describeError(error),
        variant: "error",
      });
    },
  });

  const completed = loop.stage === "completed";

  return (
    <Dialog open={open} onOpenChange={(value) => (!value ? onClose() : undefined)}>
      <DialogContent
        title={
          completed
            ? `${loop.key} is completed`
            : isFasttrackQuickClose
              ? `Close ${loop.key}`
              : `${loop.key} completion and QA`
        }
        description={
          isFasttrackQuickClose
            ? "Close this Fasttrack Loop directly or opt into formal QA."
            : "Accepting implementation and accepting QA are separate human decisions."
        }
        className="w-[min(880px,96vw)]"
      >
        {completed ? (
          <p className="rounded-lg border border-[var(--success)] p-3 text-sm text-[var(--success)]">
            The Loop is completed and read-only. Its immutable snapshot is available in Board
            history.
          </p>
        ) : (
          <WhenAnswered
            queries={queries}
            what={loop.qa ? "what is still open and the QA cycle" : "what is still open"}
            shape={<ClosingShape withQa={loop.qa !== null} />}
          >
            {() => (
              <div className="flex flex-col gap-4">
                <PocUnanswered
                  boardId={boardId}
                  loopId={loop.id}
                  open={facts.openDecisions}
                  onLeave={onClose}
                />
                <section className="flex flex-col gap-2">
                  <h2 className="text-sm font-medium">1. Accept the implementation</h2>
                  {accepted ? <p className="text-xs text-[var(--foreground)]">{accepted}</p> : null}
                  {facts.unread ? (
                    <p role="alert" className="m-0 text-xs text-[var(--destructive)]">
                      {facts.unread}
                    </p>
                  ) : null}
                  <OpenDelivery
                    tickets={unfinished}
                    accepted={choice.accepted}
                    onAcceptedChange={choice.setAccepted}
                    reasonId={unfinishedId}
                    disabled={!isHuman}
                  />
                  <UnplannedWarning tickets={facts.unplanned} />
                  {isFasttrackQuickClose ? (
                    <FasttrackCloseSection
                      note={note}
                      onNoteChange={setNote}
                      openPocDecisions={facts.openPocDecisions}
                      missingOpen={facts.missingOpen}
                      acceptOpenPoc={acceptOpenPoc}
                      onAcceptOpenPocChange={setAcceptOpenPoc}
                      isHuman={isHuman}
                      pending={accept.isPending}
                      heldByUnfinished={heldByUnfinished}
                      unfinishedId={unfinishedId}
                      onQuickClose={() => accept.mutate("fasttrack_verified")}
                      onStartFormalQa={() => accept.mutate("not_tested")}
                    />
                  ) : (
                    <>
                      <fieldset className="flex flex-col gap-2">
                        <legend className="text-xs text-[var(--muted-foreground)]">
                          Was QA performed?
                        </legend>
                        <Select
                          aria-label="QA status"
                          value={qaStatus}
                          onChange={(event) => setQaStatus(event.target.value as QaStatus)}
                          disabled={!isHuman}
                        >
                          <option value="not_tested">Not tested yet</option>
                          <option value="tested_with_issues">Tested with failures or gaps</option>
                          <option value="passed">Tested and passed outside Tralala</option>
                        </Select>
                      </fieldset>
                      {qaStatus === "passed" ? (
                        <>
                          <Field label="What was tested" htmlFor="qa-scope">
                            <Input
                              id="qa-scope"
                              value={scope}
                              onChange={(event) => setScope(event.target.value)}
                              disabled={!isHuman}
                            />
                          </Field>
                          <Field label="Results" htmlFor="qa-attestation-results">
                            <Textarea
                              id="qa-attestation-results"
                              rows={2}
                              value={results}
                              onChange={(event) => setResults(event.target.value)}
                              disabled={!isHuman}
                            />
                          </Field>
                        </>
                      ) : null}
                      <Field label="Note (optional)" htmlFor="qa-note">
                        <Input
                          id="qa-note"
                          value={note}
                          onChange={(event) => setNote(event.target.value)}
                          disabled={!isHuman}
                        />
                      </Field>
                      <div className="flex justify-end">
                        <HeldButton
                          held={accept.isPending || heldByUnfinished}
                          reasonId={heldByUnfinished ? unfinishedId : undefined}
                          disabled={!isHuman}
                          onClick={() => accept.mutate(undefined)}
                        >
                          {qaStatus === "passed"
                            ? "Accept and complete the Loop"
                            : "Accept implementation"}
                        </HeldButton>
                      </div>
                      {!isHuman ? (
                        <p className="text-xs text-[var(--warning)]">
                          Only a signed-in person can accept implementation or QA.
                        </p>
                      ) : null}
                    </>
                  )}
                </section>

                {loop.qa ? (
                  <QaDecision
                    boardId={boardId}
                    loop={loop}
                    qa={loop.qa}
                    cycle={cycle.data}
                    cycleError={cycle.error}
                    isHuman={isHuman}
                    note={note}
                    onChanged={invalidate}
                  />
                ) : null}
              </div>
            )}
          </WhenAnswered>
        )}
      </DialogContent>
    </Dialog>
  );
}
