import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { QuietPlaceholder, SkeletonLine } from "@/components/ui/placeholder";
import { useOptionalAuth } from "@/features/auth/useAuth";
import type { Loop, LoopSummary, WorkflowMode } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";
import { BulkCloseLoopsDialog } from "./BulkCloseLoopsDialog";
import { isReadyToQuickClose, toCloseableTarget } from "./fasttrackReady";
import {
  STAGE_WORDS,
  actionHref,
  loopHref,
  loopNextAction,
  notDone,
  tickets,
} from "./loopNextAction";
import { WithoutPlanChip } from "./WithoutPlanChip";

/** The line under a finished Loop's name: when it ended. */
function finishedLine(loop: Loop): string {
  if (loop.stage === "cancelled") return `Cancelled ${formatDate(loop.cancelled_at)}`;
  return `Completed ${formatDate(loop.completed_at)}`;
}

/** The quiet facts of a row: Tickets done, a finished Loop's Tickets not done, and warnings. */
function facts(loop: Loop): string[] {
  const shown: string[] = [];
  const { ticket_total: total, ticket_completed: done } = loop.progress;
  if (total > 0) shown.push(`${done} of ${tickets(total)} done`);
  const left = notDone(loop);
  if (left > 0) shown.push(`${left} not done`);
  if (loop.stage === "awaiting_qa" && loop.qa) {
    shown.push(
      "QA cycle " + String(loop.qa.cycle_number) + " · " + loop.qa.status.replaceAll("_", " "),
    );
  }
  if (loop.warnings.length > 0) {
    shown.push(loop.warnings.length === 1 ? "1 warning" : `${loop.warnings.length} warnings`);
  }
  return shown;
}

function LoopRow({
  loop,
  summary,
  summaryPending,
  boardId,
  readOnly,
  selectable,
  selected,
  onToggleSelect,
}: {
  loop: Loop;
  summary: LoopSummary | undefined;
  /** The board's summaries have not answered yet: the line and the button are not known. */
  summaryPending: boolean;
  boardId: string;
  readOnly: boolean;
  selectable: boolean;
  selected: boolean;
  onToggleSelect: () => void;
}) {
  const navigate = useNavigate();
  const action = summary ? loopNextAction(summary) : null;
  const finished = loop.stage === "completed" || loop.stage === "cancelled";
  const line = finished ? finishedLine(loop) : action?.waiting;
  const label = readOnly || finished ? null : (action?.label ?? null);
  // A finished Loop's line is its own, and a read-only row offers no action: neither waits.
  const waiting = summaryPending && !finished;
  const shown = facts(loop);
  return (
    <li className="relative flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 transition-colors hover:bg-[var(--surface-raised)]">
      {selectable ? (
        // The label is the target, 32 px over the row's link (WCAG 2.5.8): a press that misses
        // the box selects the Loop instead of opening it. Its negative margin keeps the row's layout.
        <label className="relative z-10 -m-2 flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center">
          <input
            type="checkbox"
            aria-label={`Select ${loop.name} for bulk close`}
            className="h-4 w-4 accent-[var(--primary)]"
            checked={selected}
            onChange={onToggleSelect}
          />
        </label>
      ) : null}
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
          {/* The name is the row's link; its ::after covers the row, so the whole row opens it. */}
          <Link
            to={loopHref(boardId, loop.id)}
            className="text-[15px] font-semibold text-[var(--foreground)] after:absolute after:inset-0 after:rounded-lg focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-[var(--ring)]"
          >
            {loop.name}
          </Link>
          <span className="font-mono text-xs text-[var(--foreground-faint)]">{loop.key}</span>
          <Chip>{STAGE_WORDS[loop.stage]}</Chip>
          {loop.without_plan ? <WithoutPlanChip /> : null}
        </div>
        {waiting ? (
          <QuietPlaceholder className="mt-1">
            <SkeletonLine className="h-5 w-72 max-w-full" />
          </QuietPlaceholder>
        ) : line ? (
          <p className="m-0 mt-1 text-sm text-[var(--muted-foreground)]">{line}</p>
        ) : null}
        {shown.length > 0 ? (
          <p className="m-0 mt-0.5 text-xs tabular-nums text-[var(--foreground-faint)]">
            {shown.join(" · ")}
          </p>
        ) : null}
        <p className="m-0 mt-0.5 text-xs tabular-nums text-[var(--foreground-faint)]">
          Created <time dateTime={loop.created_at}>{formatDate(loop.created_at)}</time> · Last
          modified <time dateTime={loop.updated_at}>{formatDate(loop.updated_at)}</time>
        </p>
      </div>
      {waiting && !readOnly ? (
        <QuietPlaceholder>
          <SkeletonLine className="h-8 w-32" />
        </QuietPlaceholder>
      ) : label && action ? (
        <Button
          size="sm"
          variant="secondary"
          className="relative z-10"
          aria-label={`${label}: ${loop.name}`}
          onClick={() => {
            void navigate(actionHref(boardId, loop.id, action));
          }}
        >
          {label}
        </Button>
      ) : null}
    </li>
  );
}

/**
 * A board's Loops as rows: the name (the row opens the Loop page), the key, the stage (and
 * "Without a plan" for a Loop that runs without one), what the Loop waits for and the person's next
 * action as a button, from the board's Loop summaries. Ready Fasttrack/unplanned Loops can be
 * selected and closed in one sweep via `BulkCloseLoopsDialog`.
 */
export function LoopList({
  loops,
  summaries,
  summariesPending = false,
  boardId,
  boardName,
  workflowMode = "strict",
  readOnly = false,
  framed = true,
  label,
}: {
  loops: Loop[];
  summaries: ReadonlyMap<string, LoopSummary>;
  summariesPending?: boolean | undefined;
  boardId: string;
  boardName?: string | undefined;
  workflowMode?: WorkflowMode | undefined;
  readOnly?: boolean | undefined;
  /** False inside a box of its own (an Expander), so the rows are not boxed twice. */
  framed?: boolean | undefined;
  label: string;
}) {
  const auth = useOptionalAuth();
  const actor = auth?.actor ?? null;
  const canBulkClose = !readOnly && actor?.type === "user";
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [bulkTargets, setBulkTargets] = useState<
    readonly ReturnType<typeof toCloseableTarget>[] | null
  >(null);

  const closeableById = useMemo(() => {
    const map = new Map<string, ReturnType<typeof toCloseableTarget>>();
    if (!canBulkClose) return map;
    for (const loop of loops) {
      const summary = summaries.get(loop.id);
      if (summary && isReadyToQuickClose(summary, workflowMode)) {
        map.set(
          loop.id,
          toCloseableTarget(
            { id: boardId, name: boardName, workflow_mode: workflowMode },
            summary,
            loop.version,
          ),
        );
      }
    }
    return map;
  }, [canBulkClose, loops, summaries, boardId, boardName, workflowMode]);

  const selectedTargets = [...selected]
    .map((id) => closeableById.get(id))
    .filter((item): item is NonNullable<typeof item> => item !== undefined);

  const toggle = (loopId: string) => {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(loopId)) next.delete(loopId);
      else next.add(loopId);
      return next;
    });
  };

  return (
    <>
      {selectedTargets.length > 0 ? (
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
        aria-label={label}
        className={cn(
          "divide-y divide-[var(--border-soft)] overflow-hidden",
          framed ? "card-surface" : "-mx-3.5 -my-3.5",
        )}
      >
        {loops.map((loop) => (
          <LoopRow
            key={loop.id}
            loop={loop}
            summary={summaries.get(loop.id)}
            summaryPending={summariesPending}
            boardId={boardId}
            readOnly={readOnly}
            selectable={closeableById.has(loop.id)}
            selected={selected.has(loop.id)}
            onToggleSelect={() => toggle(loop.id)}
          />
        ))}
      </ul>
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
