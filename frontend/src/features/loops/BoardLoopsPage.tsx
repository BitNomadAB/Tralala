import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { usePageTitle } from "@/app/usePageTitle";
import { EmptyState } from "@/components/ui/empty-state";
import { Expander } from "@/components/ui/expander";
import {
  Placeholder,
  SkeletonHeading,
  SkeletonLine,
  SkeletonRows,
} from "@/components/ui/placeholder";
import { ReasonButton } from "@/components/ui/reason-button";
import { Section } from "@/components/ui/section";
import { useOptionalAuth } from "@/features/auth/useAuth";
import { DeleteBoardDialog } from "@/features/boards/DeleteBoardDialog";
import { useBoardLifecycle } from "@/features/boards/useBoardLifecycle";
import { BoardDiscussions } from "@/features/discussions/BoardDiscussions";
import { answered } from "@/lib/answered";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { useAgents, useBoard, useLoopSummaries, useLoops } from "@/lib/queries";
import type { LoopSummary } from "@/lib/types";
import { BoardContext } from "./BoardContext";
import { BoardHeader, READ_ONLY_BOARD } from "./BoardHeader";
import { BoardStatusNotice } from "./BoardStatusNotice";
import { EditBoardDialog } from "./EditBoardDialog";
import { isReadyToQuickClose, toCloseableTarget } from "./fasttrackReady";
import { LoopList } from "./LoopList";
import { isFinished, loopHref } from "./loopNextAction";
import { NewLoopDialog } from "./NewLoopDialog";
import { ReadyToVerifyList } from "./ReadyToVerifyList";
import { useBoardEditing } from "./useBoardEditing";

/**
 * A board's Loops: what each waits for and the person's next action first, as rows; completed and
 * cancelled Loops folded away under "Completed (N)"; the board's own discussions, the ones on no
 * Ticket, after the Loops; the board's agents and repositories under their own expander. The
 * global board has no Loops and takes none, so its page shows its threads without the Loops.
 */
export function BoardLoopsPage() {
  const { boardId = "" } = useParams();
  const navigate = useNavigate();
  const auth = useOptionalAuth();
  const actor = auth?.actor ?? null;
  const boardQuery = useBoard(boardId);
  usePageTitle({ page: "board", board: boardQuery.data?.name });
  const loopsQuery = useLoops(boardId, true);
  const summariesAsked =
    boardQuery.data?.status === "active" || boardQuery.data?.status === "archived";
  const summariesQuery = useLoopSummaries(boardId, summariesAsked);
  // Each row's line and next action come from the summaries; a board that is not asked has none.
  const summariesPending = summariesAsked && !answered(summariesQuery);
  const agentsQuery = useAgents();
  const repositoriesQuery = useQuery({
    queryKey: ["repositories"],
    queryFn: () => api.listRepositories(),
    staleTime: 60_000,
  });
  const [creating, setCreating] = useState(false);
  const editing = useBoardEditing(boardId);
  const lifecycle = useBoardLifecycle({
    onDeleted: () => {
      void navigate("/");
    },
  });
  const summaries = useMemo(
    () =>
      new Map<string, LoopSummary>(
        (summariesQuery.data?.loops ?? []).map((summary) => [summary.id, summary]),
      ),
    [summariesQuery.data],
  );

  // The board and its Loops are the page; they come together, under one placeholder.
  if (!answered(boardQuery, loopsQuery)) return <BoardLoopsPlaceholder />;
  if (boardQuery.error || !boardQuery.data) {
    return (
      <p role="alert" className="text-sm text-[var(--destructive)]">
        {describeError(boardQuery.error, "Board unavailable.")}
      </p>
    );
  }

  const board = boardQuery.data;
  const readOnly = board.status !== "active";
  const loops = loopsQuery.data ?? [];
  const active = loops.filter((loop) => !isFinished(loop.stage));
  const awaitingQa = active.filter((loop) => loop.stage === "awaiting_qa");
  const finished = loops.filter((loop) => isFinished(loop.stage));
  const empty = loopsQuery.isSuccess && loops.length === 0;
  const readyTargets = readOnly
    ? []
    : active.flatMap((loop) => {
        const summary = summaries.get(loop.id);
        return summary && isReadyToQuickClose(summary, board.workflow_mode)
          ? [toCloseableTarget(board, summary, loop.version)]
          : [];
      });

  return (
    <section className="flex flex-col gap-6">
      <BoardHeader
        board={board}
        showNewLoop={!empty}
        onNewLoop={() => setCreating(true)}
        onEdit={() => editing.open(board)}
        onLifecycle={(type) => lifecycle.run(type, board)}
        onDelete={() => lifecycle.askDelete(board)}
      />

      <BoardStatusNotice board={board} />

      {board.is_global ? null : (
        <ReadyToVerifyList targets={readyTargets} isHuman={actor?.type === "user"} />
      )}

      {awaitingQa.length > 0 && !readOnly ? (
        <section aria-label="Awaiting QA" className="card-surface grid gap-2 px-4 py-3">
          <h2 className="font-semibold text-[var(--warning)]">Awaiting QA ({awaitingQa.length})</h2>
          {awaitingQa.map((loop) => (
            <div
              key={loop.id}
              className="flex flex-wrap items-center justify-between gap-2 text-sm"
            >
              <span>
                <b>{loop.key}</b> · {loop.name}
              </span>
              <Link
                className="font-medium text-[var(--primary)] underline"
                to={loopHref(boardId, loop.id) + "?dialog=completion"}
              >
                {loop.qa?.status === "rejected" ? "Restart QA" : "Review QA"}
                <span className="sr-only"> for {loop.key}</span>
              </Link>
            </div>
          ))}
        </section>
      ) : null}

      {/* Under the board's h1, so an h2: a heading level is never skipped. */}
      {board.is_global ? null : (
        <Section
          title="Current Loops"
          count={loopsQuery.isSuccess ? active.length : undefined}
          level={2}
        >
          {loopsQuery.error ? (
            <p role="alert" className="text-sm text-[var(--destructive)]">
              {describeError(loopsQuery.error, "Could not load the Loops.")}
            </p>
          ) : empty ? (
            <div className="card-surface flex flex-wrap items-center justify-between gap-3 px-4 py-3.5">
              <EmptyState message="No Loops yet. A Loop starts with its Info: what you want and why." />
              <ReasonButton
                onClick={() => setCreating(true)}
                disabledReason={readOnly ? READ_ONLY_BOARD : undefined}
              >
                <Plus size={15} /> New Loop
              </ReasonButton>
            </div>
          ) : active.length === 0 ? (
            <EmptyState className="card-surface px-4 py-3.5" message="No Loop is open right now." />
          ) : (
            <LoopList
              label="Current Loops"
              loops={active}
              summaries={summaries}
              summariesPending={summariesPending}
              boardId={boardId}
              boardName={board.name}
              workflowMode={board.workflow_mode}
              readOnly={readOnly}
            />
          )}
        </Section>
      )}

      {finished.length > 0 ? (
        <Expander title={`Completed (${finished.length})`}>
          <LoopList
            label="Completed Loops"
            loops={finished}
            summaries={summaries}
            boardId={boardId}
            readOnly
            framed={false}
          />
        </Expander>
      ) : null}

      <BoardDiscussions boardId={boardId} readOnly={readOnly} />

      <Expander title="Agents and repositories">
        <BoardContext
          agentIds={board.agent_ids}
          repositoryIds={board.repository_ids}
          agents={agentsQuery}
          repositories={repositoriesQuery}
        />
      </Expander>

      <EditBoardDialog {...editing.dialog} />
      <DeleteBoardDialog {...lifecycle.deleteDialog} />
      {board.is_global ? null : (
        <NewLoopDialog
          boardId={boardId}
          open={creating}
          onOpenChange={setCreating}
          workflowMode={board.workflow_mode}
          defaultExecutionPolicy={board.default_execution_policy}
        />
      )}
    </section>
  );
}

/**
 * The board page's frame while the board and its Loops load: the name and the line under it, then
 * "Current Loops" with its rows, where the page draws them.
 */
function BoardLoopsPlaceholder() {
  return (
    <Placeholder what="the board">
      <div className="flex flex-col gap-2">
        <SkeletonHeading className="h-8" />
        <SkeletonLine className="w-1/2" />
      </div>
      <div className="mt-3 flex flex-col gap-3">
        <SkeletonLine className="h-5 w-40" />
        <SkeletonRows count={3} />
      </div>
    </Placeholder>
  );
}
