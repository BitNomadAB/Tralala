import { RefreshCw } from "lucide-react";
import { useId } from "react";
import { Button } from "@/components/ui/button";
import { HeldButton } from "@/components/ui/held-button";
import { Field, Input } from "@/components/ui/input";
import type { PlanReviewDecision } from "@/lib/types";
import { ticketsText } from "./roadmapPlan";
import { useFocusBack } from "./useFocusBack";

/**
 * Feedback, reset and the human decision on the open Analysis or RoadMap. "Reset" asks first: the
 * warning is read out and describes "Reset and clear", the focus waits on Cancel, and Cancel gives
 * it back to "Reset" (WCAG 2.4.3, 4.1.3). Where it goes after a reset is the caller's (`onReset`).
 */
export function ScopeReview({
  scopeLabel,
  isHuman,
  readOnly,
  feedback,
  onFeedbackChange,
  canReset,
  confirmReset,
  onConfirmResetChange,
  resetPending,
  onReset,
  resetTickets = 0,
  canRequestChanges,
  canReview,
  approveInBrief = false,
  approved,
  reviewPending,
  onDecision,
  approveLabel,
  approveNote,
  onRegenerate,
  regenerateDisabled = false,
  regenerateBusy = false,
}: {
  scopeLabel: string;
  isHuman: boolean;
  readOnly: boolean;
  feedback: string;
  onFeedbackChange: (value: string) => void;
  canReset: boolean;
  confirmReset: boolean;
  onConfirmResetChange: (confirm: boolean) => void;
  resetPending: boolean;
  onReset: () => void;
  /** The plan's Tickets on the Kanban, which a RoadMap reset takes off. */
  resetTickets?: number | undefined;
  /**
   * There is text to send back, the runs list has answered and no board agent is writing the
   * version for people that would replace it. A decision binds to the revisions on screen.
   */
  canRequestChanges: boolean;
  /** As `canRequestChanges`, and both versions are current: approvable. */
  canReview: boolean;
  /** The brief above carries the approve button (an analysis brief), so it is not repeated here. */
  approveInBrief?: boolean | undefined;
  approved: boolean;
  reviewPending: boolean;
  onDecision: (decision: PlanReviewDecision) => void;
  /** The approve button's words when they say more than "Approve RoadMap" ("· 3 Tickets"). */
  approveLabel?: string | undefined;
  /** The line under the decision: the revision it binds to and what approving does. */
  approveNote?: string | null | undefined;
  /** Writes the scope again from its approved input and the feedback above (the RoadMap review). */
  onRegenerate?: (() => void) | undefined;
  regenerateDisabled?: boolean | undefined;
  /** A run is starting or being followed; Regenerate keeps the focus it may have. */
  regenerateBusy?: boolean | undefined;
}) {
  const label = approveLabel ?? `Approve ${scopeLabel}`;
  const resetId = useId();
  const warningId = useId();
  useFocusBack(confirmReset, () => document.getElementById(resetId));
  return (
    <div className="flex flex-col gap-2 border-t border-[var(--border)] pt-3">
      {!isHuman ? (
        <p className="text-xs text-[var(--warning)]">
          Approving is a human decision; agents can generate and comment only.
        </p>
      ) : null}
      <Field label="Feedback (optional)" htmlFor="loop-review-feedback">
        <Input
          id="loop-review-feedback"
          value={feedback}
          onChange={(event) => onFeedbackChange(event.target.value)}
          maxLength={20000}
          disabled={readOnly || !isHuman}
        />
      </Field>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          {canReset ? (
            confirmReset ? (
              <>
                <span id={warningId} role="alert" className="text-xs text-[var(--destructive)]">
                  Resetting clears the {scopeLabel} and any approval behind it. It has to be
                  generated again.
                  {resetTickets > 0
                    ? ` Its ${ticketsText(resetTickets)} ${resetTickets === 1 ? "leaves" : "leave"} the Kanban: those nobody touched are deleted, the others archived.`
                    : null}
                </span>
                <HeldButton
                  size="sm"
                  variant="danger"
                  held={resetPending}
                  aria-describedby={warningId}
                  onClick={onReset}
                >
                  Reset and clear
                </HeldButton>
                {/* The safe choice takes the focus, as the question before an Info save does. */}
                <Button
                  size="sm"
                  variant="ghost"
                  autoFocus
                  onClick={() => onConfirmResetChange(false)}
                >
                  Cancel
                </Button>
              </>
            ) : (
              <Button
                id={resetId}
                size="sm"
                variant="danger"
                disabled={resetPending}
                onClick={() => onConfirmResetChange(true)}
              >
                Reset {scopeLabel}
              </Button>
            )
          ) : null}
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2">
          {onRegenerate ? (
            <HeldButton
              variant="outline"
              held={regenerateBusy && !readOnly && isHuman && !regenerateDisabled}
              disabled={readOnly || !isHuman || regenerateDisabled || regenerateBusy}
              onClick={onRegenerate}
            >
              <RefreshCw size={14} /> Regenerate {scopeLabel}
            </HeldButton>
          ) : null}
          {/* Pressed, a decision keeps the focus on its button: busy, then "Approved". */}
          <HeldButton
            variant="outline"
            held={reviewPending}
            disabled={readOnly || !canRequestChanges}
            onClick={() => onDecision("changes_requested")}
          >
            Request changes
          </HeldButton>
          {approveInBrief ? null : (
            <HeldButton
              held={reviewPending || approved}
              disabled={readOnly || !canReview}
              onClick={() => onDecision("approved")}
            >
              {approved ? "Approved" : label}
            </HeldButton>
          )}
        </div>
      </div>
      {onRegenerate ? (
        <p className="m-0 text-right text-xs text-[var(--muted-foreground)]">
          Regenerate writes a new {scopeLabel} from the approved analysis and the feedback above.
          The current plan stays until you approve the new one; then its Tickets nobody has touched
          are removed.
        </p>
      ) : null}
      {approveNote && !approved ? (
        <p className="m-0 text-right text-xs text-[var(--muted-foreground)]">{approveNote}</p>
      ) : null}
    </div>
  );
}
