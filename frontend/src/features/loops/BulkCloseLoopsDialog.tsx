import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, XCircle } from "lucide-react";
import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, Input } from "@/components/ui/input";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import type { CloseableLoopTarget } from "./fasttrackReady";

interface CloseOutcome {
  target: CloseableLoopTarget;
  status: "closed" | "failed";
  error?: string | undefined;
}

/**
 * Closes multiple selected ready Loops in one sweep and reports explicit per-Loop outcomes so
 * partial failures (e.g. 409 version_conflict or unfinished_changed) are never hidden.
 */
export function BulkCloseLoopsDialog({
  open,
  targets,
  onClose,
  onCompleted,
}: {
  open: boolean;
  targets: readonly CloseableLoopTarget[];
  onClose: () => void;
  onCompleted: () => void;
}) {
  const queryClient = useQueryClient();
  const [note, setNote] = useState("");
  const [acceptOpenPoc, setAcceptOpenPoc] = useState(true);
  const [running, setRunning] = useState(false);
  const [outcomes, setOutcomes] = useState<CloseOutcome[] | null>(null);
  const noteId = useId();
  const pocBoxId = useId();

  const totalOpenPoc = targets.reduce((sum, item) => sum + item.openPocDecisions, 0);

  const runClose = async () => {
    setRunning(true);
    const results: CloseOutcome[] = [];
    const touchedBoards = new Set<string>();

    for (const target of targets) {
      try {
        const version =
          target.version ?? (await api.getLoop(target.boardId, target.loopId)).version;
        await api.acceptImplementation(target.boardId, target.loopId, {
          version,
          accepted: true,
          ...(target.withoutPlan ? {} : { qa_status: "fasttrack_verified" }),
          ...(acceptOpenPoc && target.openPocDecisions > 0
            ? { accept_open_poc_decisions: true }
            : {}),
          note,
        });
        results.push({ target, status: "closed" });
        touchedBoards.add(target.boardId);
      } catch (error) {
        results.push({
          target,
          status: "failed",
          error: describeError(error, "Could not close this Loop."),
        });
      }
    }

    for (const boardId of touchedBoards) {
      void queryClient.invalidateQueries({ queryKey: keys.loopSummaries(boardId) });
      void queryClient.invalidateQueries({ queryKey: keys.waitingLoops });
      void queryClient.invalidateQueries({ queryKey: keys.loops(boardId, false) });
      void queryClient.invalidateQueries({ queryKey: keys.loops(boardId, true) });
      void queryClient.invalidateQueries({ queryKey: keys.history(boardId, {}) });
    }
    setOutcomes(results);
    setRunning(false);
    if (touchedBoards.size > 0) onCompleted();
  };

  const closedCount = outcomes ? outcomes.filter((item) => item.status === "closed").length : 0;
  const failedCount = outcomes ? outcomes.filter((item) => item.status === "failed").length : 0;

  return (
    <Dialog open={open} onOpenChange={(value) => (!value && !running ? onClose() : undefined)}>
      <DialogContent
        title={`Close ${targets.length} ${targets.length === 1 ? "Loop" : "Loops"}`}
        description="Each selected Loop is verified and closed individually; any failure is reported per Loop."
        className="w-[min(640px,96vw)]"
      >
        {outcomes ? (
          <div className="flex flex-col gap-3">
            <p className="m-0 text-sm text-[var(--foreground)]">
              Closed {closedCount} of {outcomes.length}.
              {failedCount > 0 ? ` ${failedCount} could not be closed.` : ""}
            </p>
            <ul className="m-0 flex list-none flex-col gap-2 p-0 text-sm">
              {outcomes.map(({ target, status, error }) => (
                <li
                  key={`${target.boardId}/${target.loopId}`}
                  className="flex items-start gap-2 rounded-lg border border-[var(--border)] p-2.5"
                >
                  {status === "closed" ? (
                    <CheckCircle2
                      size={16}
                      aria-hidden="true"
                      className="mt-0.5 shrink-0 text-[var(--success)]"
                    />
                  ) : (
                    <XCircle
                      size={16}
                      aria-hidden="true"
                      className="mt-0.5 shrink-0 text-[var(--destructive)]"
                    />
                  )}
                  <div className="min-w-0 flex-1">
                    <p className="m-0 font-medium text-[var(--foreground)]">
                      <span className="font-mono text-xs text-[var(--muted-foreground)]">
                        {target.loopKey}
                      </span>{" "}
                      {target.loopName}
                    </p>
                    <p
                      className={
                        status === "closed"
                          ? "m-0 text-xs text-[var(--success)]"
                          : "m-0 text-xs text-[var(--destructive)]"
                      }
                    >
                      {status === "closed" ? "Closed" : error}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
            <div className="flex justify-end">
              <Button type="button" onClick={onClose}>
                Done
              </Button>
            </div>
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            <ul className="m-0 flex max-h-56 list-none flex-col gap-1.5 overflow-y-auto p-0 text-sm">
              {targets.map((target) => (
                <li
                  key={`${target.boardId}/${target.loopId}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-[var(--surface-2)] px-3 py-2"
                >
                  <span>
                    <span className="font-mono text-xs text-[var(--muted-foreground)]">
                      {target.loopKey}
                    </span>{" "}
                    <strong className="font-medium">{target.loopName}</strong>
                    {target.boardName ? (
                      <span className="text-xs text-[var(--muted-foreground)]">
                        {" "}
                        · {target.boardName}
                      </span>
                    ) : null}
                  </span>
                  <span className="text-xs tabular-nums text-[var(--muted-foreground)]">
                    {target.ticketsCompleted}/{target.ticketsTotal} done
                  </span>
                </li>
              ))}
            </ul>

            {totalOpenPoc > 0 ? (
              <label
                htmlFor={pocBoxId}
                className="flex items-center gap-2 text-sm text-[var(--foreground)]"
              >
                <input
                  id={pocBoxId}
                  type="checkbox"
                  className="h-4 w-4 accent-[var(--primary)]"
                  checked={acceptOpenPoc}
                  onChange={(event) => setAcceptOpenPoc(event.target.checked)}
                  disabled={running}
                />
                <span>Approve open POC decisions ({totalOpenPoc})</span>
              </label>
            ) : null}

            <Field label="Note (optional)" htmlFor={noteId}>
              <Input
                id={noteId}
                value={note}
                onChange={(event) => setNote(event.target.value)}
                disabled={running}
              />
            </Field>

            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" disabled={running} onClick={onClose}>
                Cancel
              </Button>
              <Button
                type="button"
                disabled={running || targets.length === 0}
                onClick={() => void runClose()}
              >
                {running
                  ? "Closing…"
                  : `Close ${targets.length} ${targets.length === 1 ? "Loop" : "Loops"}`}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
