import { useId } from "react";
import { Button } from "@/components/ui/button";
import { HeldButton } from "@/components/ui/held-button";
import { Field, Input } from "@/components/ui/input";

/**
 * One-click closing controls for a planned Loop on a Fasttrack board: closes directly with
 * `qa_status: "fasttrack_verified"` (no mandatory attestation form), optionally marks all open POC
 * decisions as OK in the same transaction, and leaves formal QA as an explicit opt-in button.
 */
export function FasttrackCloseSection({
  note,
  onNoteChange,
  openPocDecisions,
  missingOpen,
  acceptOpenPoc,
  onAcceptOpenPocChange,
  isHuman,
  pending,
  heldByUnfinished,
  unfinishedId,
  onQuickClose,
  reviewing,
  onStartFormalQa,
}: {
  note: string;
  onNoteChange: (value: string) => void;
  openPocDecisions: number;
  missingOpen: number;
  acceptOpenPoc: boolean;
  onAcceptOpenPocChange: (checked: boolean) => void;
  isHuman: boolean;
  pending: boolean;
  heldByUnfinished: boolean;
  unfinishedId: string;
  onQuickClose: () => void;
  reviewing: boolean;
  onStartFormalQa: () => void;
}) {
  const noteId = useId();
  const pocCheckboxId = useId();

  return (
    <div className="flex flex-col gap-3">
      {openPocDecisions > 0 ? (
        <label
          htmlFor={pocCheckboxId}
          className="flex items-start gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface-2)] p-3 text-sm text-[var(--foreground)]"
        >
          <input
            id={pocCheckboxId}
            type="checkbox"
            className="mt-0.5 h-4 w-4 accent-[var(--primary)]"
            checked={acceptOpenPoc}
            onChange={(event) => onAcceptOpenPocChange(event.target.checked)}
            disabled={!isHuman || pending}
          />
          <span>
            Approve open POC decisions ({openPocDecisions})
            {missingOpen > 0 ? (
              <span className="mt-0.5 block text-xs text-[var(--muted-foreground)]">
                {missingOpen} missing-from-person {missingOpen === 1 ? "item stays" : "items stay"}{" "}
                open.
              </span>
            ) : null}
          </span>
        </label>
      ) : null}

      <Field label="Note (optional)" htmlFor={noteId}>
        <Input
          id={noteId}
          value={note}
          onChange={(event) => onNoteChange(event.target.value)}
          disabled={!isHuman || pending}
        />
      </Field>

      <div className="flex flex-wrap items-center justify-end gap-2">
        {!reviewing ? (
          <Button
            variant="outline"
            type="button"
            disabled={!isHuman || pending || heldByUnfinished}
            onClick={onStartFormalQa}
          >
            Start formal QA
          </Button>
        ) : null}
        <HeldButton
          held={pending || heldByUnfinished}
          reasonId={heldByUnfinished ? unfinishedId : undefined}
          disabled={!isHuman}
          onClick={onQuickClose}
        >
          Close Loop (verified)
        </HeldButton>
      </div>

      {!isHuman ? (
        <p className="text-xs text-[var(--warning)]">
          Only a signed-in person can close a Loop or start formal QA.
        </p>
      ) : null}
    </div>
  );
}
