import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, Input, Textarea } from "@/components/ui/input";
import { ReasonButton } from "@/components/ui/reason-button";
import { useFieldErrors } from "@/components/ui/useFieldErrors";
import { fieldProblems } from "@/lib/fieldProblems";
import { TITLE_HINT, TITLE_MAX } from "./discussionRowRules";

/**
 * Dialog to edit a discussion thread's title and opening question. The title is a few plain words
 * for people, at most 80 characters; a refusal of the server that names the title or the question
 * (`422 title_invalid`) shows under that field and takes focus there.
 * Mount with a key per opening so local drafts stay fresh.
 */
export function EditDiscussionDialog({
  open,
  initialTitle,
  initialGoal,
  pending,
  onClose,
  onSave,
}: {
  open: boolean;
  initialTitle: string;
  initialGoal: string;
  pending: boolean;
  onClose: () => void;
  /** Saves; `onRefused` gets the server's refusal, for the fields it names. */
  onSave: (title: string, goal: string, onRefused: (error: Error) => void) => void;
}) {
  const titleId = useId();
  const goalId = useId();
  const [title, setTitle] = useState(initialTitle);
  const [goal, setGoal] = useState(initialGoal);
  const errors = useFieldErrors();
  const trimmedTitle = title.trim();
  const trimmedGoal = goal.trim();
  const disabledReason = pending
    ? "Saving…"
    : trimmedTitle === ""
      ? "Enter a title"
      : trimmedGoal === ""
        ? "Enter a question"
        : null;

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent
        title="Edit discussion"
        description="Update the title or opening question of this thread."
      >
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (disabledReason) return;
            onSave(trimmedTitle, trimmedGoal, (error) =>
              errors.report(fieldProblems(error, { title: titleId, goal: goalId })),
            );
          }}
        >
          <Field htmlFor={titleId} label="Title" hint={TITLE_HINT} error={errors.errorOf(titleId)}>
            <Input
              id={titleId}
              value={title}
              maxLength={TITLE_MAX}
              onChange={(event) => {
                setTitle(event.target.value);
                errors.set(titleId, null);
              }}
            />
          </Field>
          <Field htmlFor={goalId} label="Question" error={errors.errorOf(goalId)}>
            <Textarea
              id={goalId}
              rows={5}
              value={goal}
              onChange={(event) => {
                setGoal(event.target.value);
                errors.set(goalId, null);
              }}
            />
          </Field>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="quiet" onClick={onClose}>
              Cancel
            </Button>
            <ReasonButton type="submit" disabledReason={disabledReason}>
              Save changes
            </ReasonButton>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
