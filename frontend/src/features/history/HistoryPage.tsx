import { ArrowLeft, Search } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { usePageTitle } from "@/app/usePageTitle";
import { Badge } from "@/components/ui/badge";
import { Input, Select } from "@/components/ui/input";
import { KeptAnswer } from "@/components/ui/kept-answer";
import {
  Placeholder,
  QuietPlaceholder,
  SkeletonCrumbs,
  SkeletonLine,
  SkeletonRows,
} from "@/components/ui/placeholder";
import { useAnnounceResults } from "@/features/boards/resultAnnouncements";
import { answered } from "@/lib/answered";
import { describeError } from "@/lib/describeError";
import { useBoard, useHistory } from "@/lib/queries";
import type { HistorySummary } from "@/lib/types";
import { ClosedWithoutPlan, HistoryRecordDialog } from "./HistoryRecordDialog";

/** "1 record", "3 records"; what the list says above it and what a screen reader hears. */
function recordCountWords(total: number): string {
  return total === 1 ? "1 record" : `${total} records`;
}

/** The search the server says it ran (`meta.engine`), "like" when it names none. */
function searchEngine(engine: unknown): string {
  return typeof engine === "string" ? engine : "like";
}

/**
 * A board's history: the records of its closed Loops, found by words, source and QA result. Until
 * the first answer the list is a placeholder; a new search keeps the records found until its own
 * answer comes, dimmed and inert, so the list is not emptied on every key and no record of the
 * previous search is opened as if it were a result of the new one.
 */
export function HistoryPage() {
  const { boardId = "" } = useParams();
  const boardQuery = useBoard(boardId);
  usePageTitle({ page: "history", board: boardQuery.data?.name });
  const [q, setQ] = useState("");
  const [sourceKind, setSourceKind] = useState("");
  const [qaStatus, setQaStatus] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const historyQuery = useHistory(boardId, {
    q: q.trim() || undefined,
    source_kind: sourceKind || undefined,
    qa_status: qaStatus || undefined,
  });

  const items: HistorySummary[] = historyQuery.data?.items ?? [];
  const total = historyQuery.data?.meta?.total ?? items.length;
  useAnnounceResults(
    JSON.stringify([q.trim(), sourceKind, qaStatus]),
    historyQuery.data !== undefined && !historyQuery.isFetching,
    total === 0 ? "No historical records match this search." : `${recordCountWords(total)}.`,
  );

  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        {/* The way back names the board, so it comes with the name; the history says what loads. */}
        {answered(boardQuery) ? (
          <Link
            to={`/boards/${boardId}`}
            className="inline-flex items-center gap-1 text-xs text-[var(--muted-foreground)] hover:underline"
          >
            <ArrowLeft size={13} /> {boardQuery.data?.name ?? "Board"}
          </Link>
        ) : (
          <QuietPlaceholder>
            <SkeletonCrumbs count={1} />
          </QuietPlaceholder>
        )}
        <h1 className="ml-1 text-lg font-semibold">Board history</h1>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search
              size={14}
              className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]"
            />
            <Input
              className="h-8 w-56 pl-8"
              placeholder="Search history"
              aria-label="Search history"
              value={q}
              onChange={(event) => setQ(event.target.value)}
            />
          </div>
          <Select
            className="h-8 w-auto"
            aria-label="Filter by source"
            value={sourceKind}
            onChange={(event) => setSourceKind(event.target.value)}
          >
            <option value="">Any source</option>
            <option value="native">Completed in Tralala</option>
            <option value="imported_legacy">Imported legacy</option>
          </Select>
          <Select
            className="h-8 w-auto"
            aria-label="Filter by QA status"
            value={qaStatus}
            onChange={(event) => setQaStatus(event.target.value)}
          >
            <option value="">Any QA status</option>
            <option value="accepted">QA accepted</option>
            <option value="unknown">Unknown</option>
          </Select>
        </div>
      </div>

      {!answered(historyQuery) ? (
        <Placeholder what="the history">
          <SkeletonLine className="h-3 w-32" />
          <SkeletonRows count={4} />
        </Placeholder>
      ) : historyQuery.error ? (
        <p role="alert" className="text-sm text-[var(--destructive)]">
          {describeError(historyQuery.error, "Could not read the history.")}
        </p>
      ) : (
        <KeptAnswer stale={historyQuery.isPlaceholderData} className="flex flex-col gap-4">
          <p className="text-xs text-[var(--muted-foreground)]">
            {recordCountWords(total)} · {searchEngine(historyQuery.data?.meta?.engine)} search
          </p>
          <HistoryList items={items} onOpen={setSelected} />
        </KeptAnswer>
      )}

      {selected ? (
        <HistoryRecordDialog
          boardId={boardId}
          historyId={selected}
          onClose={() => setSelected(null)}
        />
      ) : null}
    </section>
  );
}

/** The records found, each a button that opens it; a sentence when there are none. */
function HistoryList({
  items,
  onOpen,
}: {
  items: readonly HistorySummary[];
  onOpen: (id: string) => void;
}) {
  return items.length === 0 ? (
    <p className="rounded-lg border border-dashed border-[var(--border)] p-4 text-xs text-[var(--muted-foreground)]">
      No historical records match this search.
    </p>
  ) : (
    <ul className="flex flex-col gap-2">
      {items.map((record) => (
        <li key={record.id}>
          <button
            type="button"
            className="card-surface flex w-full flex-wrap items-center gap-2 p-3 text-left hover:border-[var(--primary)]"
            onClick={() => onOpen(record.id)}
          >
            <span className="font-mono text-xs text-[var(--muted-foreground)]">
              {record.loop_key ?? "—"}
            </span>
            <span className="text-sm font-medium">{record.loop_name}</span>
            <Badge tone={record.source_kind === "native" ? "success" : "warning"}>
              {record.source_kind === "native" ? "completed" : "imported legacy"}
            </Badge>
            {record.without_plan ? (
              <ClosedWithoutPlan />
            ) : (
              <Badge tone={record.qa_status === "accepted" ? "success" : "neutral"}>
                QA {record.qa_status}
              </Badge>
            )}
            <span className="ml-auto text-xs text-[var(--muted-foreground)]">
              {new Date(
                record.completed_at ?? record.imported_at ?? record.created_at,
              ).toLocaleString()}
            </span>
            {record.label ? (
              <span className="w-full text-xs text-[var(--warning)]">{record.label}</span>
            ) : null}
          </button>
        </li>
      ))}
    </ul>
  );
}
