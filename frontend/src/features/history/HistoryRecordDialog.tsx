import { useQuery } from "@tanstack/react-query";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Placeholder, SkeletonCard, SkeletonLine } from "@/components/ui/placeholder";
import { answered } from "@/lib/answered";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { renderMarkdown } from "@/lib/markdown";
import { keys } from "@/lib/queries";
import type { HistoryDetail } from "@/lib/types";
import { HistoryAskedDecisions } from "./HistoryAskedDecisions";
import { snapshotDocuments, snapshotNotes } from "./historySnapshot";

/** What the dialog says in place of a text the snapshot does not hold. */
const UNREADABLE = "This text could not be read from the snapshot.";

function SnapshotText({ content }: { content: string | null }) {
  return content === null ? (
    <p className="text-[var(--muted-foreground)]">{UNREADABLE}</p>
  ) : (
    renderMarkdown(content, { headingLevel: 3 })
  );
}

/** What a record of a Loop closed without a plan says in place of a QA result: it had no QA. */
export function ClosedWithoutPlan() {
  return <Badge tone="brand">Closed without a plan</Badge>;
}

/** One record of the board's history, read-only, in a dialog over the list. */
export function HistoryRecordDialog({
  boardId,
  historyId,
  onClose,
}: {
  boardId: string;
  historyId: string;
  onClose: () => void;
}) {
  const detail = useQuery({
    queryKey: keys.historyRecord(boardId, historyId),
    queryFn: () => api.getHistoryRecord(boardId, historyId),
  });
  const record: HistoryDetail | undefined = detail.data;
  const documents = record ? snapshotDocuments(record.envelope) : [];
  const notes = record ? snapshotNotes(record.envelope) : [];

  return (
    <Dialog open onOpenChange={(open) => (!open ? onClose() : undefined)}>
      <DialogContent
        title={record ? record.loop_name : "History record"}
        description={
          // Only a legacy import carries a label; every other record has "" and gets this sentence.
          // Nothing until the record has come, so the sentence is never the wrong one.
          record === undefined
            ? undefined
            : record.label !== ""
              ? record.label
              : "Read-only snapshot captured when the Loop was completed."
        }
        className="w-[min(920px,96vw)]"
      >
        {!answered(detail) ? (
          <Placeholder what="the record">
            <SkeletonLine className="w-1/2" />
            <SkeletonCard />
            <SkeletonCard />
          </Placeholder>
        ) : !record ? (
          <div className="flex flex-col items-start gap-3">
            <p role="alert" className="text-sm text-[var(--destructive)]">
              The record could not be read: {describeError(detail.error)}
            </p>
            <Button disabled={detail.isFetching} onClick={() => void detail.refetch()}>
              Try again
            </Button>
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--muted-foreground)]">
              <span className="font-mono">{record.loop_key ?? "imported"}</span>
              {record.without_plan ? <ClosedWithoutPlan /> : <span>QA {record.qa_status}</span>}
              <span>hash {record.content_hash.slice(0, 12)}…</span>
            </div>
            {record.warnings.length > 0 ? (
              <ul className="rounded-lg border border-[var(--warning)] p-2 text-xs text-[var(--warning)]">
                {record.warnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            ) : null}
            <HistoryAskedDecisions envelope={record.envelope} />
            {documents.map((document) => (
              <section key={document.kind} className="flex flex-col gap-1">
                <h2 className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
                  {document.kind.replace("_", " ")}
                </h2>
                {/* A long document scrolls in its box; taking focus lets a keyboard scroll it. */}
                <div
                  role="group"
                  aria-label={`${document.kind.replace("_", " ")} text`}
                  tabIndex={0}
                  className="max-h-64 overflow-y-auto rounded-lg border border-[var(--border)] p-2 text-sm scrollbar-thin"
                >
                  <SnapshotText content={document.content} />
                </div>
              </section>
            ))}
            {notes.length > 0 ? (
              <section className="flex flex-col gap-1">
                <h2 className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
                  Notes
                </h2>
                <div
                  role="group"
                  aria-label="Notes text"
                  tabIndex={0}
                  className="max-h-64 overflow-y-auto rounded-lg border border-[var(--border)] p-2 text-sm scrollbar-thin"
                >
                  <ol className="flex flex-col gap-1.5">
                    {notes.map((note) => (
                      <li key={note.id}>
                        <span className="text-xs text-[var(--muted-foreground)]">
                          {note.author_name}
                        </span>
                        <SnapshotText content={note.content} />
                      </li>
                    ))}
                  </ol>
                </div>
              </section>
            ) : null}
            {record.artifacts.length > 0 ? (
              <section className="flex flex-col gap-1">
                <h2 className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
                  Evidence
                </h2>
                <ul className="text-xs text-[var(--muted-foreground)]">
                  {record.artifacts.map((artifact) => (
                    <li key={artifact.id}>
                      {artifact.filename} · {artifact.media_type} · {artifact.inclusion}
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
            <div className="flex justify-end">
              <Button variant="ghost" onClick={onClose}>
                Close
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
