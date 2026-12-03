import { Loader2 } from "lucide-react";
import type { PlanScope } from "./loopUi";
import { planBusyLine, type PlanLockPhase } from "./planLock";

/**
 * Stands in for a scope's document and its review while a board agent writes it, first for AI and
 * then for people, so nothing half-written is read or approved. The status region is on the page
 * while the document shows too, empty, so a screen reader reads each phase once as it begins
 * (WCAG 4.1.3) and nothing while the runs are polled. The spinner turns only where motion is
 * welcome; under reduced motion it is a steady mark beside the words (WCAG 2.3.3).
 */
export function PlanBusy({ scope, phase }: { scope: PlanScope; phase: PlanLockPhase | null }) {
  return (
    <div
      role="status"
      className={
        phase
          ? "mt-3 flex min-h-48 flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-[var(--border)] p-6 text-center"
          : undefined
      }
    >
      {phase ? (
        <>
          <Loader2
            size={20}
            aria-hidden="true"
            className="text-[var(--primary)] motion-safe:animate-spin"
          />
          <p className="m-0 text-sm font-medium">{planBusyLine(scope, phase)}</p>
          <p className="m-0 text-xs text-[var(--muted-foreground)]">
            {scope === "analysis" ? "The analysis" : "The RoadMap"} shows here when it is ready to
            review.
          </p>
        </>
      ) : null}
    </div>
  );
}
