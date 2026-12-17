import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { HeldButton } from "@/components/ui/held-button";
import { Field, Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { apiErrorDescription } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import type { DefaultExecutionPolicy, ExecutionPolicy, WorkflowMode } from "@/lib/types";
import { LoopExecutionPolicyField } from "./LoopExecutionPolicyField";

/**
 * "New Loop": a name on one line, nothing else; creating it opens the new Loop's page, where the
 * goal is written into Info, the document the analysis reads. A second field for the goal would ask
 * for the same thing twice.
 */
export function NewLoopDialog({
  boardId,
  open,
  onOpenChange,
  workflowMode = "strict",
  defaultExecutionPolicy = "analysis_gate",
}: {
  boardId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  workflowMode?: WorkflowMode | undefined;
  defaultExecutionPolicy?: DefaultExecutionPolicy | undefined;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const isFasttrack = workflowMode === "fasttrack";
  const [policyChoice, setPolicyChoice] = useState<ExecutionPolicy | null>(null);
  const policy: ExecutionPolicy = policyChoice ?? defaultExecutionPolicy;

  const createLoop = useMutation({
    mutationFn: () =>
      api.createLoop(
        boardId,
        isFasttrack ? { name: name.trim(), execution_policy: policy } : { name: name.trim() },
      ),
    onSuccess: (loop) => {
      onOpenChange(false);
      setName("");
      setPolicyChoice(null);
      void queryClient.invalidateQueries({ queryKey: keys.loopsPrefix(boardId) });
      void queryClient.invalidateQueries({ queryKey: keys.waitingLoops });
      void queryClient.invalidateQueries({ queryKey: keys.board(boardId) });
      toast.push({ title: "Loop created", variant: "success" });
      void navigate(`/boards/${boardId}/loops/${loop.id}`);
    },
    onError: (error) => {
      toast.push({
        title: "Could not create the Loop",
        description: apiErrorDescription(error),
        variant: "error",
      });
    },
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="New Loop"
        description="A Loop owns its own Kanban and planning documents. Its goal goes into Info, on the next page."
      >
        <form
          className="flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (name.trim()) createLoop.mutate();
          }}
        >
          <Field label="Name" htmlFor="loop-name">
            <Input
              id="loop-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              required
              autoFocus
              maxLength={200}
            />
          </Field>
          {isFasttrack ? (
            <LoopExecutionPolicyField
              id="new-loop-execution-policy"
              value={policy}
              onChange={setPolicyChoice}
              disabled={createLoop.isPending}
            />
          ) : null}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" type="button" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <HeldButton type="submit" held={createLoop.isPending} disabled={!name.trim()}>
              {createLoop.isPending ? "Creating…" : "Create Loop"}
            </HeldButton>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
