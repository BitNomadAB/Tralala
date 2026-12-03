import { useId, useRef } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Field, Select, Textarea } from "@/components/ui/input";
import { ReasonButton } from "@/components/ui/reason-button";
import { Section } from "@/components/ui/section";
import { focusTarget, useFocusAfter } from "@/features/cards/useFocusAfter";
import { describeError } from "@/lib/describeError";
import { charactersUsed, WORK_INSTRUCTION_TEXT_MAX } from "@/lib/workInstructions";
import {
  DEFAULT_VALUE,
  heldValue,
  KEPT_VALUE,
  modeLabel,
  savedValue,
  TEMPORARY_VALUE,
  useWorkInstructionChoice,
} from "./useWorkInstructionChoice";

/** What the work instruction is for and what Tralala cannot do about it, in one line. */
export const WORK_INSTRUCTION_RULE =
  "An agent keeps its work within this. Tralala cannot check it, so give the agent's machine no more access than this allows.";
/** Temporary's placeholder while no answer has given the default text. */
const PLACEHOLDER_FALLBACK = "Say how far the work goes: a branch, a merge, a push, a deploy.";

/** The instruction's text as it is stored: plain text, never Markdown or HTML. */
function InstructionText({ text }: { text: string }) {
  return (
    <p className="m-0 whitespace-pre-wrap break-words rounded-md bg-[var(--surface-raised)] p-2.5">
      {text}
    </p>
  );
}

/**
 * "How far the work goes" under Info, between the Info editor and Stops: the Loop's work
 * instruction, which an agent reads and keeps its work in the repository within. A person in a Loop
 * that takes writes chooses it in a Select: Default or one of their own saved instructions saves at
 * once; Temporary opens a text for this Loop alone that only Save sends. A custom instruction that
 * matches none of the reader's own is offered as kept in this Loop. Choosing it is not an edit of
 * Info, so it makes no revision and invalidates no analysis. Without `canEdit` the mode and the
 * text show, with no controls.
 */
export function LoopWorkInstruction({
  boardId,
  loopId,
  canEdit,
}: {
  boardId: string;
  loopId: string;
  /** A person in a Loop that takes writes. */
  canEdit: boolean;
}) {
  const root = useRef<HTMLDivElement>(null);
  const focusAfter = useFocusAfter();
  const selectId = useId();
  const draftId = useId();
  const choice = useWorkInstructionChoice(boardId, loopId, canEdit, () =>
    focusAfter(() => focusTarget(root.current, "work-instruction")),
  );
  const { held, draft, problems } = choice;
  const loading = !held || (canEdit && choice.savedList.isPending);
  const unchanged = held?.mode === "temporary" && draft?.trim() === held.text;
  const saveReason = choice.saving
    ? "Saving…"
    : (draft ?? "").trim() === ""
      ? "Write the instruction first."
      : unchanged
        ? "Nothing changed yet."
        : null;

  return (
    <Section title="How far the work goes" level={3} className="mt-2">
      <div ref={root} className="grid gap-2 text-sm">
        <p className="m-0 text-[var(--muted-foreground)]">{WORK_INSTRUCTION_RULE}</p>
        {choice.instruction.error ? (
          <p role="alert" className="m-0 text-[var(--destructive)]">
            {describeError(choice.instruction.error, "The work instruction could not be read.")}
          </p>
        ) : loading ? (
          <p className="m-0 text-[var(--muted-foreground)]">Loading the work instruction…</p>
        ) : !canEdit ? (
          <>
            <p className="m-0 font-medium">{modeLabel(held)}</p>
            <InstructionText text={held.text} />
          </>
        ) : (
          <>
            <Field label="Work instruction" htmlFor={selectId}>
              <Select
                id={selectId}
                data-focus-target="work-instruction"
                className="sm:max-w-md"
                value={choice.value}
                onChange={(event) => choice.choose(event.target.value)}
              >
                <option value={DEFAULT_VALUE}>Default</option>
                {choice.saved.length > 0 ? (
                  <optgroup label="Your saved instructions">
                    {choice.saved.map((entry) => (
                      <option key={entry.id} value={savedValue(entry.id)}>
                        {entry.name}
                      </option>
                    ))}
                  </optgroup>
                ) : null}
                {held.mode === "custom" && heldValue(held, choice.saved) === KEPT_VALUE ? (
                  <option
                    value={KEPT_VALUE}
                  >{`${held.name ?? "Custom"} (kept in this Loop)`}</option>
                ) : null}
                <option value={TEMPORARY_VALUE}>Temporary</option>
              </Select>
            </Field>
            {choice.savedList.error ? (
              <p role="alert" className="m-0 text-xs text-[var(--destructive)]">
                {describeError(
                  choice.savedList.error,
                  "Your saved instructions could not be read.",
                )}
              </p>
            ) : choice.saved.length === 0 ? (
              <p className="m-0 text-xs text-[var(--muted-foreground)]">
                Save your own instructions under{" "}
                <Link to="/settings" className="text-[var(--primary)] underline">
                  Settings
                </Link>
                .
              </p>
            ) : null}
            {draft === null ? (
              <>
                {choice.shownText === null ? null : <InstructionText text={choice.shownText} />}
                {held.mode === "temporary" && choice.value === TEMPORARY_VALUE ? (
                  <Button
                    size="sm"
                    variant="outline"
                    className="justify-self-start"
                    onClick={() => choice.choose(TEMPORARY_VALUE)}
                  >
                    Edit temporary text
                  </Button>
                ) : null}
              </>
            ) : (
              <div className="grid gap-2 rounded-md bg-[var(--surface-raised)] p-2.5">
                <Field
                  label="Temporary work instruction"
                  htmlFor={draftId}
                  hint={`For this Loop alone. ${charactersUsed(draft, WORK_INSTRUCTION_TEXT_MAX)}.`}
                  error={problems.text}
                >
                  <Textarea
                    id={draftId}
                    autoFocus
                    rows={4}
                    maxLength={WORK_INSTRUCTION_TEXT_MAX}
                    placeholder={choice.defaultText ?? PLACEHOLDER_FALLBACK}
                    value={draft}
                    onChange={(event) => choice.setDraft(event.target.value)}
                  />
                </Field>
                <div className="flex flex-wrap items-start gap-2">
                  <ReasonButton
                    variant="secondary"
                    size="sm"
                    disabledReason={saveReason}
                    onClick={choice.saveDraft}
                  >
                    Save
                  </ReasonButton>
                  <Button variant="ghost" size="sm" onClick={choice.cancelDraft}>
                    Cancel
                  </Button>
                </div>
              </div>
            )}
            {problems.other ? (
              <p role="alert" className="m-0 text-xs text-[var(--destructive)]">
                {problems.other}
              </p>
            ) : null}
          </>
        )}
      </div>
    </Section>
  );
}
