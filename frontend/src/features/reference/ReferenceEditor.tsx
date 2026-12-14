import { useId } from "react";
import { Button } from "@/components/ui/button";
import { Label, Textarea } from "@/components/ui/input";
import { ReasonButton } from "@/components/ui/reason-button";
import { describeError } from "@/lib/describeError";
import { renderMarkdown } from "@/lib/markdown";
import type { ReferenceMaterial } from "@/lib/types";
import { cn } from "@/lib/utils";
import { characterCount, STALE_MESSAGE, useReferenceDraft } from "./useReferenceDraft";

/** Who gets the text, and what never belongs in it: shown above the editor. */
export const SECRET_WARNING =
  "Every agent connected to this board gets this text, hosted services included. Never write passwords, keys or other secrets in it.";

/** The text as the agents get it, through the same renderer every Markdown text in the app uses. */
export function ReferencePreview({ text, label }: { text: string; label: string }) {
  return (
    <div
      role="region"
      aria-label={label}
      className="min-h-40 overflow-auto rounded-lg border border-[var(--border)] bg-[var(--surface-raised)] p-3 text-sm leading-relaxed"
    >
      {text.trim() === "" ? (
        <span className="text-xs text-[var(--muted-foreground)]">Nothing to preview yet</span>
      ) : (
        renderMarkdown(text, { headingLevel: 3 })
      )}
    </div>
  );
}

/**
 * A person writes the board's reference material: the text on the left, the preview on the right,
 * which follows every key. Under them the count against the limit and Save, which is held while
 * nothing changed, while it saves and while the text is over the limit. A save that someone else's
 * save overtook shows the stale message and keeps the text.
 */
export function ReferenceEditor({
  boardId,
  material,
}: {
  boardId: string;
  material: ReferenceMaterial;
}) {
  const fieldId = useId();
  const countId = useId();
  const draft = useReferenceDraft(boardId, material);
  const max = material.max_characters;
  const used = characterCount(draft.text);
  const over = used > max;
  const saveReason = draft.saving
    ? "Saving…"
    : over
      ? `The text is ${used - max} characters over the limit.`
      : !draft.changed
        ? "No changes to save"
        : null;

  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-3 md:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={fieldId}>Reference material</Label>
          <Textarea
            id={fieldId}
            rows={16}
            aria-describedby={countId}
            value={draft.text}
            onChange={(event) => draft.setText(event.target.value)}
            placeholder="How this board's work is done: conventions, terms, where things are, what to avoid."
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <span className="text-sm font-medium" aria-hidden="true">
            Preview
          </span>
          <ReferencePreview text={draft.text} label="Preview" />
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p
          id={countId}
          className={cn(
            "m-0 text-xs tabular-nums",
            over ? "text-[var(--destructive)]" : "text-[var(--muted-foreground)]",
          )}
        >
          {used} of {max} characters
        </p>
        <ReasonButton disabledReason={saveReason} onClick={draft.save}>
          Save
        </ReasonButton>
      </div>
      {draft.stale ? (
        <div
          role="alert"
          className="flex flex-wrap items-center gap-2 text-sm text-[var(--destructive)]"
        >
          <p className="m-0">{STALE_MESSAGE}</p>
          <Button size="sm" variant="secondary" onClick={draft.loadNewest}>
            Load the newest version
          </Button>
        </div>
      ) : draft.error ? (
        <p role="alert" className="m-0 text-sm text-[var(--destructive)]">
          {describeError(draft.error, "The reference material could not be saved.")}
        </p>
      ) : null}
    </div>
  );
}
