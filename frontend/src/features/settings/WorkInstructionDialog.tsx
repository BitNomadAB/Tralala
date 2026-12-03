import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { HeldButton } from "@/components/ui/held-button";
import { Field, Input, Textarea } from "@/components/ui/input";
import { useFieldErrors } from "@/components/ui/useFieldErrors";
import { problemAt } from "@/lib/fieldProblems";
import {
  charactersUsed,
  WORK_INSTRUCTION_NAME_MAX,
  WORK_INSTRUCTION_TEXT_MAX,
  workInstructionProblems,
} from "@/lib/workInstructions";

/** A saved instruction as the dialog edits it; `id` is null for a new one. */
export interface WorkInstructionDraft {
  id: string | null;
  name: string;
  text: string;
}

/**
 * Adds or edits one of the person's own work instructions: a name on one line and the text. What
 * the server refuses shows by the field it names (a taken name, a breached limit); the rest, such
 * as a full list, shows above the buttons. `onSave` resolves once the list holds the change; the
 * caller closes the dialog then.
 */
export function WorkInstructionDialog({
  initial,
  onSave,
  onClose,
}: {
  initial: WorkInstructionDraft;
  onSave: (draft: WorkInstructionDraft) => Promise<unknown>;
  onClose: () => void;
}) {
  const nameId = useId();
  const textId = useId();
  const fields = useFieldErrors();
  const [draft, setDraft] = useState(initial);
  const [saving, setSaving] = useState(false);
  const [other, setOther] = useState<string | null>(null);

  async function submit() {
    setOther(null);
    const missing = [
      ...problemAt(nameId, draft.name.trim() === "" ? "Give it a name." : null),
      ...problemAt(textId, draft.text.trim() === "" ? "Write the instruction." : null),
    ];
    if (fields.report(missing)) return;
    setSaving(true);
    try {
      await onSave(draft);
    } catch (error) {
      const problems = workInstructionProblems(error, "The work instruction was not saved.");
      fields.report([...problemAt(nameId, problems.name), ...problemAt(textId, problems.text)]);
      setOther(problems.other);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open onOpenChange={(open) => (!open ? onClose() : undefined)}>
      <DialogContent
        title={initial.id ? "Edit work instruction" : "New work instruction"}
        description="How far an agent's work on a Loop goes in the repository: a branch, a merge, a push, a deploy."
      >
        <form
          className="flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            void submit();
          }}
        >
          <Field
            label="Name"
            htmlFor={nameId}
            hint={`One line, at most ${WORK_INSTRUCTION_NAME_MAX} characters.`}
            error={fields.errorOf(nameId)}
          >
            <Input
              id={nameId}
              value={draft.name}
              maxLength={WORK_INSTRUCTION_NAME_MAX}
              onChange={(event) => {
                fields.set(nameId, null);
                setDraft({ ...draft, name: event.target.value });
              }}
            />
          </Field>
          <Field
            label="Instruction"
            htmlFor={textId}
            hint={charactersUsed(draft.text, WORK_INSTRUCTION_TEXT_MAX)}
            error={fields.errorOf(textId)}
          >
            <Textarea
              id={textId}
              rows={6}
              value={draft.text}
              maxLength={WORK_INSTRUCTION_TEXT_MAX}
              onChange={(event) => {
                fields.set(textId, null);
                setDraft({ ...draft, text: event.target.value });
              }}
            />
          </Field>
          {other ? (
            <p role="alert" className="m-0 text-xs text-[var(--destructive)]">
              {other}
            </p>
          ) : null}
          <div className="flex items-center gap-2">
            <HeldButton type="submit" size="sm" held={saving}>
              Save instruction
            </HeldButton>
            <Button type="button" size="sm" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
