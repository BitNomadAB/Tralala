import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, Input, Textarea } from "@/components/ui/input";
import { ReasonButton } from "@/components/ui/reason-button";

/**
 * Dialog to edit a discussion thread's title and opening question.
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
  onSave: (title: string, goal: string) => void;
}) {
  const titleId = useId();
  const goalId = useId();
  const [title, setTitle] = useState(initialTitle);
  const [goal, setGoal] = useState(initialGoal);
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
            onSave(trimmedTitle, trimmedGoal);
          }}
        >
          <Field htmlFor={titleId} label="Title">
            <Input
              id={titleId}
              value={title}
              maxLength={200}
              onChange={(event) => setTitle(event.target.value)}
            />
          </Field>
          <Field htmlFor={goalId} label="Question">
            <Textarea
              id={goalId}
              rows={5}
              value={goal}
              onChange={(event) => setGoal(event.target.value)}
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
