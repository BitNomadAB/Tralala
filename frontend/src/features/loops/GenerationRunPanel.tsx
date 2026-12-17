import { describeRunCost, describeRunRepositories } from "@/lib/loopRuns";
import type { GenerationRun } from "@/lib/types";
import type { PlanScope } from "./loopUi";
import { RunPhases } from "./RunPhases";
import { runPurpose } from "./runStatus";

interface RunPanelProps {
  scope: PlanScope;
  run: GenerationRun;
  onDismiss: (() => void) | undefined;
}

/** The run's steps under the button that started it, on screens too narrow for the panel beside. */
export function GenerationRunPanel({ scope, run, onDismiss }: RunPanelProps) {
  return (
    <div className="mt-2 2xl:hidden">
      <RunPhases purpose={runPurpose(scope, run)} run={run} compact onDismiss={onDismiss} />
    </div>
  );
}

/**
 * The run's steps beside the documents on a wide screen: the Plan tab's second column, and it
 * stays in view below the app bar while the page scrolls.
 */
export function GenerationRunAside({ scope, run, onDismiss }: RunPanelProps) {
  return (
    <aside aria-label="Run steps" className="sticky top-20 hidden self-start 2xl:block">
      <RunPhases purpose={runPurpose(scope, run)} run={run} onDismiss={onDismiss} />
    </aside>
  );
}

/**
 * One line on the scope's last run: its outcome, when, by whom and from which repositories. Not a
 * live region: a working run is announced once per stage (`useRunAnnouncement`) and its end by a
 * toast, so this line changing with every poll would only say it all again. It is drawn once the
 * runs list has answered; until then the scope's placeholder stands in for it.
 */
export function LastRunStatus({
  scope,
  lastRun,
  unread = false,
}: {
  scope: PlanScope;
  lastRun: GenerationRun | undefined;
  /** The runs list failed, so whether a run was made is not known. */
  unread?: boolean | undefined;
}) {
  return (
    <p
      className={`mt-2 text-xs ${
        lastRun?.status === "failed"
          ? "text-[var(--destructive)]"
          : "text-[var(--muted-foreground)]"
      }`}
    >
      {lastRun ? (
        <>
          Last {scope} run {lastRun.status}
          {lastRun.error_message ? ` — ${lastRun.error_message}` : ""} ·{" "}
          {new Date(lastRun.created_at).toLocaleString()}
          {lastRun.agent_name ? ` · ${lastRun.agent_name}` : ""}
          {describeRunCost(lastRun)?.replace(/^/, " · ") ?? ""}
          {describeRunRepositories(lastRun) ? (
            <>
              {" · based on "}
              {describeRunRepositories(lastRun)}
            </>
          ) : null}
        </>
      ) : unread ? (
        "The runs of this Loop could not be read."
      ) : (
        `No ${scope} run yet for this Loop.`
      )}
    </p>
  );
}
