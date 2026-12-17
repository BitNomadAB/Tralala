import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { HeldButton } from "@/components/ui/held-button";
import { Field, Input, Textarea } from "@/components/ui/input";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { apiErrorDescription } from "@/lib/describeError";
import type { ExecutionPolicy, Loop, WorkflowMode } from "@/lib/types";
import { LoopExecutionPolicyField } from "./LoopExecutionPolicyField";

/** "Edit Loop": its name, broad goal and (on Fasttrack boards) execution policy. */
export function LoopEditDialog({
  boardId,
  loop,
  workflowMode = "strict",
  onClose,
  onChanged,
}: {
  boardId: string;
  loop: Loop;
  workflowMode?: WorkflowMode | undefined;
  onClose: () => void;
  onChanged: () => void;
}) {
  const toast = useToast();
  const [name, setName] = useState(loop.name);
  const [goal, setGoal] = useState(loop.goal);
  const isFasttrack = workflowMode === "fasttrack";
  const initialPolicy: ExecutionPolicy = loop.execution_policy ?? "gated";
  const [policy, setPolicy] = useState<ExecutionPolicy>(initialPolicy);

  const save = useMutation({
    mutationFn: () =>
      api.updateLoop(boardId, loop.id, {
        version: loop.version,
        name: name.trim(),
        goal,
        ...(isFasttrack && policy !== initialPolicy ? { execution_policy: policy } : {}),
      }),
    onSuccess: () => {
      onChanged();
      onClose();
      toast.push({ title: "Loop saved", variant: "success" });
    },
    onError: (error) => {
      toast.push({
        title: "Could not save the Loop",
        description: apiErrorDescription(error),
        variant: "error",
      });
    },
  });

  return (
    <Dialog open onOpenChange={(open) => (!open ? onClose() : undefined)}>
      <DialogContent title="Edit Loop" description="The Loop's name and its broad goal.">
        <form
          className="flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (name.trim()) save.mutate();
          }}
        >
          <Field label="Name" htmlFor="edit-loop-name">
            <Input
              id="edit-loop-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              required
              autoFocus
              maxLength={200}
            />
          </Field>
          <Field label="Broad goal" htmlFor="edit-loop-goal">
            <Textarea
              id="edit-loop-goal"
              rows={3}
              value={goal}
              onChange={(event) => setGoal(event.target.value)}
              maxLength={20000}
            />
          </Field>
          {isFasttrack ? (
            <LoopExecutionPolicyField
              id="edit-loop-execution-policy"
              value={policy}
              onChange={setPolicy}
              disabled={save.isPending}
            />
          ) : null}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" type="button" onClick={onClose}>
              Cancel
            </Button>
            <HeldButton type="submit" held={save.isPending} disabled={!name.trim()}>
              {save.isPending ? "Saving…" : "Save"}
            </HeldButton>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
