import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bot } from "lucide-react";
import { useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { HeldButton } from "@/components/ui/held-button";
import { Field, Select } from "@/components/ui/input";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { generationAgents } from "@/lib/boardAgents";
import { describeError } from "@/lib/describeError";
import { keys, useAgents, useBoard, useLoopAgents } from "@/lib/queries";
import type { Loop } from "@/lib/types";
import { type AgentChanges, changedChoices, type PurposeKey, PURPOSES } from "./loopAgentChoices";

/**
 * Which agent this Loop prefers per purpose. A stored choice only fills in the default of the next
 * run; the run dialog can still deviate, and the server still refuses an agent the board dropped.
 * A select shows what is stored until the person changes it, and Save sends only what they
 * changed, so two people who change different purposes at once keep both. A refusal is shown and
 * the stored choices and the board's agents are read again; the person's own changes stay.
 */
export function LoopAgentsDialog({
  boardId,
  loop,
  open,
  onClose,
}: {
  boardId: string;
  loop: Loop;
  open: boolean;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const boardQuery = useBoard(boardId);
  const agentsQuery = useAgents();
  const preferencesQuery = useLoopAgents(boardId, loop.id);
  const [changes, setChanges] = useState<AgentChanges>({});

  const boardAgents = useMemo(
    () => generationAgents(agentsQuery.data ?? [], boardQuery.data?.agent_ids).agents,
    [agentsQuery.data, boardQuery.data?.agent_ids],
  );

  const stored = preferencesQuery.data;
  const preferencesKey = ["loop-agents", boardId, loop.id];

  const save = useMutation({
    mutationFn: (payload: Partial<Record<PurposeKey, string | null>>) =>
      api.setLoopAgents(boardId, loop.id, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: preferencesKey });
      toast.push({ title: "Loop agents saved", variant: "success" });
      onClose();
    },
    onError: (error) => {
      toast.push({
        title: "Could not save the Loop agents",
        description: describeError(error, undefined),
        variant: "error",
      });
      void queryClient.invalidateQueries({ queryKey: preferencesKey });
      void queryClient.invalidateQueries({ queryKey: keys.board(boardId) });
    },
  });

  return (
    <Dialog open={open} onOpenChange={(next) => (!next ? onClose() : undefined)}>
      <DialogContent
        title={`${loop.key} agents`}
        description="Which agent this Loop uses by default for each generation. Board members only."
      >
        <form
          className="flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            const payload = changedChoices(changes, stored);
            if (Object.keys(payload).length === 0) onClose();
            else save.mutate(payload);
          }}
        >
          {PURPOSES.map((entry) => (
            <Field key={entry.key} label={entry.label} htmlFor={`loop-agent-${entry.purpose}`}>
              <Select
                id={`loop-agent-${entry.purpose}`}
                value={changes[entry.key] ?? stored?.[entry.key] ?? ""}
                onChange={(event) =>
                  setChanges((current) => ({ ...current, [entry.key]: event.target.value }))
                }
              >
                <option value="">Board default</option>
                {boardAgents.map((agent) => (
                  <option key={agent.id} value={agent.id}>
                    {agent.name}
                    {agent.model ? ` · ${agent.model}` : ""}
                  </option>
                ))}
              </Select>
            </Field>
          ))}
          {boardAgents.length === 0 ? (
            <p className="text-xs text-[var(--warning)]">
              This board lists no agent that can generate. Pick agents on the board first.
            </p>
          ) : (
            <p className="flex items-center gap-1.5 text-xs text-[var(--muted-foreground)]">
              <Bot size={11} /> Only agents selected on the board are offered here.
            </p>
          )}
          <div className="flex items-center gap-2">
            <HeldButton type="submit" size="sm" held={save.isPending}>
              Save agents
            </HeldButton>
            <Button type="button" size="sm" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
