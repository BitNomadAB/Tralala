import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { HeldButton } from "@/components/ui/held-button";
import { Field, Input } from "@/components/ui/input";
import { WhenAnswered } from "@/components/ui/placeholder";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import type { Loop, WorkflowMode } from "@/lib/types";
import { ClosingShape } from "./ClosingShape";
import { OpenDelivery } from "./OpenDelivery";
import { PocUnanswered } from "./PocUnanswered";
import { useClosingFacts } from "./useClosingFacts";
import { useUnfinishedChoice } from "./useUnfinishedChoice";

/** What the completion dialog is given, for a Loop with a plan and for one without. */
export interface CompletionDialogProps {
  boardId: string;
  loop: Loop;
  workflowMode?: WorkflowMode | undefined;
  open: boolean;
  isHuman: boolean;
  onClose: () => void;
  onChanged: () => void;
}

/**
 * The completion dialog of a Loop without a plan (`without_plan`): one decision of a signed-in
 * person closes it. It asks no QA question and has no QA section, and it warns about no work outside
 * a plan, since every Ticket of such a Loop is its work. The Tickets still open (`open_delivery`)
 * hold "Close the Loop" up until the person has said for each one shown whether it is done: the
 * ones called done are completed by the closing, and each one left reads Not done. The server reads
 * only the version, the acceptance, the note and those choices with the Tickets they were made for. The body waits, under one placeholder, for the Tickets still open and
 * the POC decisions not answered, so Close is never offered before the list it decides on has come
 * and no warning comes in above it later.
 */
export function LoopCloseDialog({
  boardId,
  loop,
  open,
  isHuman,
  onClose,
  onChanged,
}: CompletionDialogProps) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [note, setNote] = useState("");
  const [acceptOpenPoc, setAcceptOpenPoc] = useState(true);
  const facts = useClosingFacts(boardId, loop.id);
  const { unfinished } = facts;
  const choice = useUnfinishedChoice(unfinished);
  const heldByUnfinished = isHuman && unfinished.length > 0 && !choice.decided;
  const unfinishedId = useId();
  const pocCheckboxId = useId();

  const close = useMutation({
    mutationFn: () =>
      api.acceptImplementation(boardId, loop.id, {
        version: loop.version,
        accepted: true,
        note,
        ...(acceptOpenPoc && facts.openPocDecisions > 0 ? { accept_open_poc_decisions: true } : {}),
        ...choice.fields,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: keys.loop(boardId, loop.id) });
      void queryClient.invalidateQueries({ queryKey: keys.readiness(boardId, loop.id) });
      void queryClient.invalidateQueries({ queryKey: keys.pocDecisions(boardId, loop.id) });
      void queryClient.invalidateQueries({ queryKey: keys.loopSummaries(boardId) });
      void queryClient.invalidateQueries({ queryKey: keys.waitingLoops });
      void queryClient.invalidateQueries({ queryKey: keys.history(boardId, {}) });
      onChanged();
      toast.push({ title: "Loop closed", variant: "success" });
    },
    onError: (error) => {
      // A refusal for Tickets this dialog did not know were open, or for a list that changed since
      // the person chose (`409 unfinished_changed`), shows the current list.
      void queryClient.invalidateQueries({ queryKey: keys.readiness(boardId, loop.id) });
      toast.push({
        title: "Could not close the Loop",
        description: describeError(error),
        variant: "error",
      });
    },
  });

  const completed = loop.stage === "completed";

  return (
    <Dialog open={open} onOpenChange={(value) => (!value ? onClose() : undefined)}>
      <DialogContent
        title={completed ? `${loop.key} is completed` : `Close ${loop.key}`}
        description="One decision closes a Loop without a plan. No QA is asked for."
        className="w-[min(640px,96vw)]"
      >
        {completed ? (
          <p className="rounded-lg border border-[var(--success)] p-3 text-sm text-[var(--success)]">
            The Loop is closed and read-only. Board history shows it as closed without a plan.
          </p>
        ) : (
          <WhenAnswered queries={facts.queries} what="what is still open" shape={<ClosingShape />}>
            {() => (
              <div className="flex flex-col gap-3">
                <PocUnanswered
                  boardId={boardId}
                  loopId={loop.id}
                  open={facts.openDecisions}
                  onLeave={onClose}
                />
                {facts.unread ? (
                  <p role="alert" className="m-0 text-xs text-[var(--destructive)]">
                    {facts.unread}
                  </p>
                ) : null}
                <OpenDelivery
                  tickets={unfinished}
                  choices={choice.choices}
                  onChoicesChange={choice.setChoices}
                  reasonId={unfinishedId}
                  disabled={!isHuman}
                />
                {facts.openPocDecisions > 0 ? (
                  <label
                    htmlFor={pocCheckboxId}
                    className="flex items-start gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface-2)] p-3 text-sm text-[var(--foreground)]"
                  >
                    <input
                      id={pocCheckboxId}
                      type="checkbox"
                      className="mt-0.5 h-4 w-4 accent-[var(--primary)]"
                      checked={acceptOpenPoc}
                      onChange={(event) => setAcceptOpenPoc(event.target.checked)}
                      disabled={!isHuman || close.isPending}
                    />
                    <span>Approve open POC decisions ({facts.openPocDecisions})</span>
                  </label>
                ) : null}
                <Field label="Note (optional)" htmlFor="close-note">
                  <Input
                    id="close-note"
                    value={note}
                    onChange={(event) => setNote(event.target.value)}
                    disabled={!isHuman}
                  />
                </Field>
                <div className="flex justify-end">
                  <HeldButton
                    held={close.isPending || heldByUnfinished}
                    reasonId={heldByUnfinished ? unfinishedId : undefined}
                    disabled={!isHuman}
                    onClick={() => close.mutate()}
                  >
                    Close the Loop
                  </HeldButton>
                </div>
                {!isHuman ? (
                  <p className="text-xs text-[var(--warning)]">
                    Only a signed-in person can close a Loop.
                  </p>
                ) : null}
              </div>
            )}
          </WhenAnswered>
        )}
      </DialogContent>
    </Dialog>
  );
}
