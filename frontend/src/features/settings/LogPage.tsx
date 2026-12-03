import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useEffect } from "react";
import { usePageTitle } from "@/app/usePageTitle";
import { useAuth } from "@/features/auth/useAuth";
import { useAnnounceResults } from "@/features/boards/resultAnnouncements";
import { ApiError, api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { LogExport } from "./LogExport";
import { LogFilterBar } from "./LogFilterBar";
import { factsText } from "./logFormat";
import { LogKeepDays } from "./LogKeepDays";
import { LogPager } from "./LogPager";
import { LogReport } from "./LogReport";
import {
  filteredBy,
  isFiltered,
  LOG_KEY,
  lastPage,
  selectionQuery,
  serverFilters,
  sortedBy,
  type LogPageFilters,
} from "./logSelection";
import { LogTable } from "./LogTable";
import { useLogSelection } from "./useLogSelection";

const HEADING = "Log";

/** What a screen reader hears once the rows for a new filter have arrived. */
function matchWords(total: number): string {
  if (total === 0) return "No rows match.";
  return total === 1 ? "1 row matches." : `${String(total)} rows match.`;
}

/** What a member reads at the log's address: a plain sentence, not an error screen. */
function AdministratorsOnly() {
  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-lg font-semibold">{HEADING}</h1>
      <p className="text-sm text-[var(--muted-foreground)]">
        Only an administrator reads this installation&apos;s log.
      </p>
    </section>
  );
}

/**
 * The installation's own log for an administrator: one page of 50 lines at a time, newest first,
 * filtered over the table and sorted by a column header. The filters, the order and the page live
 * in the address, so a link (`/settings/log?q=<request id>`) opens the same rows; a changed filter
 * starts at the first page. The page shown stays on screen while the next one is fetched. Under
 * the table the selection is exported and the number of days the log keeps is set, and Report a
 * problem says where a fault is reported and what goes with it.
 */
export function LogPage() {
  const { actor } = useAuth();
  usePageTitle({ page: "log" });
  const isAdmin = actor?.role === "admin";
  const { selection, select } = useLogSelection();
  const query = selectionQuery(selection);
  const logQuery = useQuery({
    queryKey: [...LOG_KEY, query],
    queryFn: () => api.listLog(query),
    enabled: isAdmin,
    placeholderData: keepPreviousData,
  });
  const data = logQuery.data;
  const total = data?.meta?.total ?? data?.rows.length ?? 0;
  const settled = data !== undefined && !logQuery.isPlaceholderData;
  const filtered = isFiltered(selection.filters);
  useAnnounceResults(JSON.stringify(selection.filters), settled, matchWords(total));
  const changeFilters = useCallback(
    (change: Partial<LogPageFilters>) => select((current) => filteredBy(current, change)),
    [select],
  );

  // A page past the last one (the log shrank under it, or a link named it) gives way to the last.
  const pastEnd = settled && data.rows.length === 0 && selection.page > lastPage(total);
  useEffect(() => {
    if (pastEnd) select((current) => ({ ...current, page: lastPage(total) }));
  }, [pastEnd, total, select]);

  if (!isAdmin || (logQuery.error instanceof ApiError && logQuery.error.status === 403)) {
    return <AdministratorsOnly />;
  }

  return (
    <section className="flex flex-col gap-4">
      <div>
        <h1 className="text-lg font-semibold">{HEADING}</h1>
        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
          What this installation wrote down about its requests, refusals and errors, newest first.
          Open a row to see every field of the line.
        </p>
        {data ? (
          <p className="mt-1 text-xs text-[var(--muted-foreground)]">{factsText(data.log)}</p>
        ) : null}
      </div>

      <LogFilterBar filters={selection.filters} onChange={changeFilters} />

      {data === undefined ? (
        logQuery.isError ? (
          <p role="alert" className="text-sm text-[var(--destructive)]">
            The log could not be read. {describeError(logQuery.error)}
          </p>
        ) : (
          <p className="text-xs text-[var(--muted-foreground)]">Loading the log…</p>
        )
      ) : data.rows.length === 0 ? (
        <p className="rounded-lg border border-dashed border-[var(--border)] p-4 text-xs text-[var(--muted-foreground)]">
          {filtered ? "No rows match" : "The log holds no rows yet."}
        </p>
      ) : (
        <>
          <LogTable
            rows={data.rows}
            selection={selection}
            busy={logQuery.isPlaceholderData}
            onSort={(column) => select((current) => sortedBy(current, column))}
          />
          <LogPager
            page={selection.page}
            offset={data.meta?.offset ?? query.offset ?? 0}
            shown={data.rows.length}
            total={total}
            settled={settled}
            onPage={(page) => select((current) => ({ ...current, page }))}
          />
        </>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <LogExport filters={serverFilters(selection.filters)} total={total} />
        <LogKeepDays />
      </div>

      <LogReport />
    </section>
  );
}
