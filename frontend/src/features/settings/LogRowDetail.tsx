import { RawText } from "@/components/ui/raw-text";
import type { LogRow } from "@/lib/types";
import { NONE } from "./logFormat";

/** The line's plain fields, in the order the server describes them. */
const FIELDS = [
  "id",
  "ts",
  "level",
  "outcome",
  "source",
  "event",
  "logger",
  "request_id",
  "method",
  "path",
  "status",
  "duration_ms",
  "actor_id",
  "tool",
  "error_code",
  "error_message",
  "error_type",
] as const satisfies readonly (keyof LogRow)[];

/**
 * Every field of one line as the server wrote it, under the field's own name: the raw record
 * behind the few plain columns of the table. The stack trace lists one frame per line and the
 * extra fields are shown as JSON.
 */
export function LogRowDetail({ row }: { row: LogRow }) {
  return (
    <div className="flex flex-col gap-3 py-2">
      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-xs">
        {FIELDS.map((field) => {
          const value = row[field];
          return (
            <div key={field} className="contents">
              <dt className="font-mono text-[var(--muted-foreground)]">{field}</dt>
              <dd className="m-0 font-mono [overflow-wrap:anywhere]">
                {value === null ? NONE : String(value)}
              </dd>
            </div>
          );
        })}
        <div className="contents">
          <dt className="font-mono text-[var(--muted-foreground)]">trace</dt>
          <dd className="m-0 font-mono">
            {row.trace === null ? (
              NONE
            ) : (
              <ol className="m-0 flex list-none flex-col gap-0.5 p-0">
                {row.trace.map((frame, index) => (
                  // A trace may name the same frame twice (recursion): the place in it is the key.
                  <li key={index} className="[overflow-wrap:anywhere]">
                    {frame.file}:{frame.line} in {frame.function}
                  </li>
                ))}
              </ol>
            )}
          </dd>
        </div>
        <div className="contents">
          <dt className="font-mono text-[var(--muted-foreground)]">extra</dt>
          <dd className="m-0">
            {row.extra === null ? (
              <span className="font-mono">{NONE}</span>
            ) : (
              <RawText text={JSON.stringify(row.extra, null, 2)} />
            )}
          </dd>
        </div>
      </dl>
    </div>
  );
}
