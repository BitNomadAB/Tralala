import { Download } from "lucide-react";
import { useId, useState } from "react";
import { buttonVariants } from "@/components/ui/buttonVariants";
import { api } from "@/lib/api";
import type { LogExportForm, LogFilters } from "@/lib/types";
import { formatCount } from "./logFormat";

/** The most rows one export holds; the server cuts a larger selection there and says so in it. */
const EXPORT_MAX_ROWS = 50_000;

const FORMS: readonly { value: LogExportForm; label: string; holds: string }[] = [
  {
    value: "public",
    label: "For a public report",
    holds:
      "The file holds the rows shown, without the people's ids, the error texts and the extra fields, and with the ids in addresses hidden. It is made to be attached to a public report.",
  },
  {
    value: "full",
    label: "Complete",
    holds:
      "The file holds the rows shown with every field, the people's ids, the error texts and the extra fields included. Keep it to the people who look after this installation.",
  },
];

/**
 * Export downloads the rows the filters select as a JSON file, in the form chosen: for a public
 * report (the default) or complete. A sentence says what the file holds before it is downloaded,
 * and a selection larger than one file holds says where the file stops. The file comes from a
 * link, so the browser fetches it with the session, as a board export is.
 */
export function LogExport({
  filters,
  total,
}: {
  filters: LogFilters;
  /** How many rows the filters select; undefined while that is not known, so nothing is said. */
  total: number | undefined;
}) {
  const id = useId();
  const [form, setForm] = useState<LogExportForm>("public");
  const chosen = FORMS.find((option) => option.value === form) ?? FORMS[0];
  return (
    <section aria-labelledby={`${id}-heading`} className="card-surface flex flex-col gap-3 p-5">
      <h2 id={`${id}-heading`} className="text-sm font-semibold">
        Export
      </h2>
      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1 text-xs text-[var(--muted-foreground)]">
          What the file is for
        </legend>
        {FORMS.map((option) => (
          <label key={option.value} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name={`${id}-form`}
              value={option.value}
              checked={form === option.value}
              onChange={() => setForm(option.value)}
              aria-describedby={form === option.value ? `${id}-holds` : undefined}
            />
            {option.label}
          </label>
        ))}
      </fieldset>
      <p id={`${id}-holds`} className="m-0 text-xs text-[var(--muted-foreground)]">
        {chosen?.holds}
      </p>
      {total !== undefined && total > EXPORT_MAX_ROWS ? (
        <p className="m-0 text-xs text-[var(--warning)]">
          The selection holds {formatCount(total)} rows. The file stops at{" "}
          {formatCount(EXPORT_MAX_ROWS)} and says that it was cut; narrow the filters to export the
          rest.
        </p>
      ) : null}
      <div>
        <a
          href={api.logExportUrl(filters, form)}
          download
          className={buttonVariants({ variant: "secondary", size: "sm" })}
        >
          <Download size={14} aria-hidden="true" /> Export
        </a>
      </div>
    </section>
  );
}
