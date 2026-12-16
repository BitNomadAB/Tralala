import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Section } from "@/components/ui/section";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import { BulkCloseLoopsDialog } from "./BulkCloseLoopsDialog";
import type { CloseableLoopTarget } from "./fasttrackReady";
import { loopHref } from "./loopNextAction";
import { missingNotice } from "./pocDecisions";

function targetKey(target: CloseableLoopTarget): string {
  return `${target.boardId}/${target.loopId}`;
}

/**
 * Compact "Ready to verify" overview for finished Fasttrack / unplanned Loops: shows each Loop's
 * summary, any open missing-from-person count, direct "Looks good -> Close" and "Create fix Ticket"
 * actions, plus multi-select bulk closing.
 */
export function ReadyToVerifyList({
  targets,
  isHuman,
  showBoard = false,
  level = 2,
  onChanged,
}: {
  targets: readonly CloseableLoopTarget[];
  isHuman: boolean;
  showBoard?: boolean | undefined;
  level?: 2 | 3 | undefined;
  onChanged?: (() => void) | undefined;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [bulkTargets, setBulkTargets] = useState<readonly CloseableLoopTarget[] | null>(null);
  const [fixingKey, setFixingKey] = useState<string | null>(null);
  const [fixTitle, setFixTitle] = useState("");
  const [closingKey, setClosingKey] = useState<string | null>(null);

  const invalidateBoard = (boardId: string, loopId: string) => {
    void queryClient.invalidateQueries({ queryKey: keys.loopSummaries(boardId) });
    void queryClient.invalidateQueries({ queryKey: keys.waitingLoops });
    void queryClient.invalidateQueries({ queryKey: keys.loops(boardId, false) });
    void queryClient.invalidateQueries({ queryKey: keys.loops(boardId, true) });
    void queryClient.invalidateQueries({ queryKey: keys.loop(boardId, loopId) });
    void queryClient.invalidateQueries({ queryKey: keys.history(boardId, {}) });
    onChanged?.();
  };

  const quickClose = useMutation({
    mutationFn: async (target: CloseableLoopTarget) => {
      setClosingKey(targetKey(target));
      const version = target.version ?? (await api.getLoop(target.boardId, target.loopId)).version;
      await api.acceptImplementation(target.boardId, target.loopId, {
        version,
        accepted: true,
        ...(target.withoutPlan ? {} : { qa_status: "fasttrack_verified" }),
        ...(target.openPocDecisions > 0 ? { accept_open_poc_decisions: true } : {}),
      });
      return target;
    },
    onSuccess: (target) => {
      setClosingKey(null);
      setSelected((current) => {
        const next = new Set(current);
        next.delete(targetKey(target));
        return next;
      });
      invalidateBoard(target.boardId, target.loopId);
      toast.push({ title: `Closed ${target.loopKey}`, variant: "success" });
    },
    onError: (error) => {
      setClosingKey(null);
      toast.push({
        title: "Could not close Loop",
        description: describeError(error),
        variant: "error",
      });
    },
  });

  const createFix = useMutation({
    mutationFn: async ({ target, title }: { target: CloseableLoopTarget; title: string }) => {
      const lists = await api.listLists(target.boardId, target.loopId);
      const first = lists[0];
      if (!first) throw new Error("This Loop has no columns to add a Ticket to.");
      await api.createCard(target.boardId, target.loopId, {
        list_id: first.id,
        title,
      });
      return target;
    },
    onSuccess: (target) => {
      setFixingKey(null);
      setFixTitle("");
      invalidateBoard(target.boardId, target.loopId);
      toast.push({ title: `Fix Ticket created in ${target.loopKey}`, variant: "success" });
    },
    onError: (error) => {
      toast.push({
        title: "Could not create fix Ticket",
        description: describeError(error),
        variant: "error",
      });
    },
  });

  if (targets.length === 0 && bulkTargets === null) return null;

  const selectedTargets = targets.filter((target) => selected.has(targetKey(target)));
  const toggleSelected = (key: string) => {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  return (
    <>
      {targets.length > 0 ? (
        <Section title="Ready to verify" count={targets.length} level={level}>
          {isHuman && selectedTargets.length > 0 ? (
            <div className="mb-2 flex items-center justify-between gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface-2)] px-3 py-2 text-sm">
              <span>
                {selectedTargets.length} {selectedTargets.length === 1 ? "Loop" : "Loops"} selected
              </span>
              <Button type="button" size="sm" onClick={() => setBulkTargets(selectedTargets)}>
                Close selected ({selectedTargets.length})
              </Button>
            </div>
          ) : null}

          <ul
            aria-label="Ready to verify"
            className="card-surface divide-y divide-[var(--border-soft)] overflow-hidden"
          >
            {targets.map((target) => {
              const key = targetKey(target);
              const isFixing = fixingKey === key;
              const isClosing = closingKey === key && quickClose.isPending;
              return (
                <li key={key} className="flex flex-col gap-2 px-4 py-3">
                  <div className="flex flex-wrap items-start gap-3">
                    {isHuman ? (
                      <input
                        type="checkbox"
                        aria-label={`Select ${target.loopName} for bulk close`}
                        className="mt-1 h-4 w-4 accent-[var(--primary)]"
                        checked={selected.has(key)}
                        onChange={() => toggleSelected(key)}
                      />
                    ) : null}
                    <div className="min-w-0 flex-1">
                      {showBoard && target.boardName ? (
                        <p className="m-0 text-xs text-[var(--foreground-faint)]">
                          {target.boardName}
                        </p>
                      ) : null}
                      <div className="flex flex-wrap items-center gap-2">
                        <Link
                          to={loopHref(target.boardId, target.loopId)}
                          className="text-[15px] font-semibold text-[var(--foreground)] hover:underline"
                        >
                          {target.loopName}
                        </Link>
                        <span className="font-mono text-xs text-[var(--foreground-faint)]">
                          {target.loopKey}
                        </span>
                        <span className="text-xs tabular-nums text-[var(--muted-foreground)]">
                          {target.ticketsCompleted}/{target.ticketsTotal} Tickets done
                        </span>
                        {target.missingOpen > 0 ? (
                          <Badge tone="warning">{missingNotice(target.missingOpen)}</Badge>
                        ) : null}
                      </div>
                      {target.goal ? (
                        <p className="m-0 mt-1 text-sm text-[var(--muted-foreground)]">
                          {target.goal}
                        </p>
                      ) : null}
                      {target.openPocDecisions > 0 ? (
                        <p className="m-0 mt-0.5 text-xs text-[var(--foreground-faint)]">
                          {target.openPocDecisions} open POC{" "}
                          {target.openPocDecisions === 1 ? "decision" : "decisions"} will be marked
                          OK on close.
                        </p>
                      ) : null}
                    </div>
                    {isHuman ? (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={isClosing || createFix.isPending}
                          onClick={() => {
                            setFixingKey(isFixing ? null : key);
                            setFixTitle("");
                          }}
                        >
                          Create fix Ticket
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          disabled={isClosing || createFix.isPending}
                          onClick={() => quickClose.mutate(target)}
                        >
                          {isClosing ? "Closing…" : "Looks good -> Close"}
                        </Button>
                      </div>
                    ) : null}
                  </div>

                  {isFixing ? (
                    <form
                      className="flex flex-wrap items-center gap-2 pl-7"
                      onSubmit={(event) => {
                        event.preventDefault();
                        const trimmed = fixTitle.trim();
                        if (trimmed) createFix.mutate({ target, title: trimmed });
                      }}
                    >
                      <Input
                        aria-label={`Fix Ticket title for ${target.loopKey}`}
                        placeholder="What needs to be fixed?"
                        value={fixTitle}
                        onChange={(event) => setFixTitle(event.target.value)}
                        className="min-w-[220px] flex-1"
                        autoFocus
                      />
                      <Button
                        type="submit"
                        size="sm"
                        disabled={createFix.isPending || fixTitle.trim() === ""}
                      >
                        {createFix.isPending ? "Adding…" : "Add fix Ticket"}
                      </Button>
                    </form>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </Section>
      ) : null}

      {bulkTargets !== null ? (
        <BulkCloseLoopsDialog
          open
          targets={bulkTargets}
          onClose={() => setBulkTargets(null)}
          onCompleted={() => setSelected(new Set())}
        />
      ) : null}
    </>
  );
}
