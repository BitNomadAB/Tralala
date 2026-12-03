import { useId } from "react";

/** The project's page for a new issue, where the template for a report is chosen. */
const NEW_ISSUE_URL = "https://github.com/BitNomadAB/Tralala/issues/new/choose";

/**
 * Report a problem: where a fault is reported and what goes with it. The link only opens the
 * project's page for a new issue; nothing on this page sends anything anywhere, and the person
 * attaches the exported file themselves. A security problem is pointed to the private way.
 */
export function LogReport() {
  const id = useId();
  return (
    <section aria-labelledby={`${id}-heading`} className="card-surface flex flex-col gap-3 p-5">
      <h2 id={`${id}-heading`} className="text-sm font-semibold">
        Report a problem
      </h2>
      <p className="m-0 text-xs text-[var(--muted-foreground)]">
        Open a new issue on the project&apos;s page and choose Report a problem. It asks for what
        happened, what you expected, the request id, the build named above and the file Export makes
        for a public report. Search the log for the request id first, so the file holds those rows,
        and read the file before you attach it.
      </p>
      <p className="m-0 text-xs text-[var(--muted-foreground)]">
        Nothing is sent from here: you write the issue and attach the file yourself. A security
        problem never goes in a public issue; the project&apos;s page says how to report it
        privately.
      </p>
      <a
        href={NEW_ISSUE_URL}
        target="_blank"
        rel="noreferrer noopener"
        className="self-start text-sm underline"
      >
        Open a new issue
      </a>
    </section>
  );
}
