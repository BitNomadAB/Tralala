import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Upload } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { usePageTitle } from "@/app/usePageTitle";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Select } from "@/components/ui/input";
import { Menu } from "@/components/ui/menu";
import { Placeholder, SkeletonCard } from "@/components/ui/placeholder";
import { Section, SectionHeader } from "@/components/ui/section";
import { useToast } from "@/components/ui/useToast";
import { useWaitingReferenceProposals } from "@/features/reference/useProposalDecision";
import { answered } from "@/lib/answered";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { useBoards, useDiscussionInbox } from "@/lib/queries";
import { useDashboardTools } from "@/webmcp/useWebMcp";
import { BoardGrid } from "./BoardGrid";
import { groupBoards, useBoardSummaries, waitingRows } from "./boardSummaries";
import { DeleteBoardDialog } from "./DeleteBoardDialog";
import { NewBoardDialog } from "./NewBoardDialog";
import { boardCountWords, useAnnounceResults } from "./resultAnnouncements";
import { useBoardLifecycle } from "./useBoardLifecycle";
import { useFollowMovedBoard } from "./useFollowMovedBoard";
import { WaitsForYou } from "./WaitsForYou";

/** The boards every request for "Waits for you" starts from: all of them, recent first. */
const ALL_BOARDS = { sort: "updated_at", order: "desc" } as const;

const BOARDS_HEADING = "dashboard-boards";

export function DashboardPage() {
  useDashboardTools();
  usePageTitle({ page: "boards" });
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [status, setStatus] = useState("");
  const [sort, setSort] = useState("updated_at");
  const [creating, setCreating] = useState(false);
  const importInput = useRef<HTMLInputElement>(null);

  const filters = useMemo(
    () => ({ status: status || undefined, sort, order: "desc" }),
    [status, sort],
  );
  const boardsQuery = useBoards(filters);
  const { data, isFetching, error } = boardsQuery;
  const followMoved = useFollowMovedBoard(data?.items, isFetching, BOARDS_HEADING);
  const lifecycle = useBoardLifecycle({
    onDone: (type, board) => {
      if (type !== "duplicate") followMoved({ boardId: board.id, archived: type === "archive" });
    },
  });
  // Unfiltered, so filtering the tiles never hides what waits; with no filter set it is the same
  // query as the tiles', so the dashboard asks for its boards once.
  const everyBoard = useBoards(ALL_BOARDS);
  const boards = data?.items ?? [];
  const { inUse, readOnly } = groupBoards(boards);
  const filtered = status !== "";
  useAnnounceResults(
    status,
    data !== undefined && !isFetching,
    boardCountWords(inUse.length, readOnly.length, filtered),
  );
  const allBoards = everyBoard.data?.items ?? [];
  const summaries = useBoardSummaries([...allBoards, ...boards]);
  const rows = waitingRows(allBoards, summaries);
  const inbox = useDiscussionInbox();
  const proposals = useWaitingReferenceProposals();
  const decisions = (inbox.data?.items ?? []).filter((row) => row.waits_for === "your_decision");
  const states = allBoards.flatMap((board) => {
    const entry = summaries.get(board.id);
    return board.status === "active" && entry ? [entry] : [];
  });

  // A new filter or sort shows the boards of the one before until its answer comes; the grids
  // say they are busy meanwhile, and nothing is announced or followed on them (`isFetching`).
  const tiles = {
    busy: boardsQuery.isPlaceholderData,
    summaries,
    onLifecycle: lifecycle.run,
    onDelete: lifecycle.askDelete,
  };

  const importMutation = useMutation({
    mutationFn: (file: File) => api.importBoard(file),
    onSuccess: (board) => {
      void queryClient.invalidateQueries({ queryKey: ["boards"] });
      toast.push({ title: "Board imported", variant: "success" });
      void navigate(`/boards/${board.id}`);
    },
    onError: (mutationError) => {
      toast.push({
        title: "Import failed",
        description: describeError(mutationError, undefined),
        variant: "error",
      });
    },
  });

  return (
    <section className="flex flex-col gap-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">Boards</h1>
        <div className="flex items-center gap-1.5">
          <input
            ref={importInput}
            type="file"
            accept="application/zip"
            className="sr-only"
            aria-label="Import board archive"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) importMutation.mutate(file);
              event.target.value = "";
            }}
          />
          <Menu
            label="More dashboard actions"
            items={[
              {
                label: "Import a board",
                icon: <Upload size={14} />,
                onSelect: () => importInput.current?.click(),
              },
            ]}
          />
          <Button onClick={() => setCreating(true)}>
            <Plus size={15} /> New board
          </Button>
        </div>
      </div>

      <WaitsForYou
        rows={rows}
        proposals={proposals.data?.items ?? []}
        discussions={decisions}
        pending={!answered(everyBoard, inbox, proposals) || states.some((entry) => entry.pending)}
        failed={states.filter((entry) => entry.failed).length}
      />

      <section aria-labelledby={BOARDS_HEADING} className="flex flex-col gap-3">
        <SectionHeader id={BOARDS_HEADING} title="Your boards" level={2} className="mb-0" />
        <div className="flex flex-wrap items-center gap-2">
          <Select
            aria-label="Filter by status"
            value={status}
            onChange={(event) => setStatus(event.target.value)}
            className="w-auto"
          >
            <option value="">All statuses</option>
            <option value="active">Active</option>
            <option value="error">Needs attention</option>
            <option value="migration_failed">Migration failed</option>
          </Select>
          <Select
            aria-label="Sort boards"
            value={sort}
            onChange={(event) => setSort(event.target.value)}
            className="w-auto"
          >
            <option value="updated_at">Recently updated</option>
            <option value="created_at">Newest</option>
            <option value="name">Name</option>
          </Select>
        </div>

        {!answered(boardsQuery) ? (
          <Placeholder what="your boards">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              <SkeletonCard />
              <SkeletonCard />
              <SkeletonCard />
            </div>
          </Placeholder>
        ) : error ? (
          <p role="alert" className="text-sm text-[var(--destructive)]">
            {describeError(error, "Could not load boards.")}
          </p>
        ) : boards.length === 0 ? (
          <EmptyState
            className="card-surface px-4 py-3.5"
            message={filtered ? "No board matches." : "No boards yet."}
            detail={filtered ? undefined : "A board holds the Loops of one project."}
          />
        ) : inUse.length === 0 ? (
          // Every board is archived: they are listed under "Archived" below.
          <EmptyState className="card-surface px-4 py-3.5" message="No active boards." />
        ) : (
          <BoardGrid label="Boards" boards={inUse} {...tiles} />
        )}
      </section>

      {readOnly.length > 0 ? (
        <Section title="Archived" count={readOnly.length} level={2}>
          <BoardGrid label="Archived boards" boards={readOnly} {...tiles} />
        </Section>
      ) : null}

      <NewBoardDialog open={creating} onOpenChange={setCreating} />
      <DeleteBoardDialog {...lifecycle.deleteDialog} />
    </section>
  );
}
