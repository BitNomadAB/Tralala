import { Pencil, Plus, Trash2 } from "lucide-react";
import { useId } from "react";
import { Button } from "@/components/ui/button";
import { Placeholder, SkeletonRows } from "@/components/ui/placeholder";
import { ReasonButton } from "@/components/ui/reason-button";
import { describeError } from "@/lib/describeError";
import { useWorkInstructions } from "@/lib/queries";
import { SAVED_WORK_INSTRUCTIONS_MAX } from "@/lib/workInstructions";
import { ConfirmDialog } from "./ConfirmDialog";
import { entryControlId, removalFocusTarget, useRemovalFocus } from "./removalFocus";
import { useWorkInstructionActions } from "./useWorkInstructionActions";
import { WorkInstructionDialog } from "./WorkInstructionDialog";

const editId = (id: string) => entryControlId("work-instruction-edit", id);

/**
 * The signed-in person's own work instructions, for every role: how far an agent's work on a Loop
 * goes in the repository, kept here to be chosen on a Loop's Info. A Loop takes a copy, so a change
 * here changes no Loop. Add and Edit open a dialog; Delete asks first. At the limit Add says why
 * it cannot be used. Until the list has come the card draws its outline and offers no Add, since
 * whether one more fits is not known yet; the row Add stands in keeps its height meanwhile.
 */
export function WorkInstructionsCard() {
  const headingId = useId();
  const list = useWorkInstructions();
  const actions = useWorkInstructionActions();
  const removalFocus = useRemovalFocus();
  const entries = list.data ?? [];
  const full = entries.length >= SAVED_WORK_INSTRUCTIONS_MAX;
  const addReason = full
    ? `You keep at most ${String(SAVED_WORK_INSTRUCTIONS_MAX)}; delete one to add another.`
    : null;

  return (
    <div className="card-surface p-5">
      <div className="flex min-h-8 flex-wrap items-center gap-2">
        <h2 id={headingId} className="text-sm font-semibold">
          Work instructions
        </h2>
        {list.isPending ? null : (
          <ReasonButton
            size="sm"
            variant="outline"
            wrapperClassName="ml-auto"
            disabledReason={addReason}
            onClick={actions.add}
          >
            <Plus size={14} /> Add instruction
          </ReasonButton>
        )}
      </div>
      <p className="mt-1 text-xs text-[var(--muted-foreground)]">
        Your own instructions for how far an agent&apos;s work on a Loop goes in the repository. A
        Loop takes a copy when you choose one on its Info, so editing or deleting one here changes
        no Loop.
      </p>

      {list.isPending ? (
        <Placeholder what="your work instructions" className="mt-3">
          <SkeletonRows count={2} />
        </Placeholder>
      ) : (
        <div className="mt-3 rounded-lg border border-[var(--border)]">
          {list.error ? (
            <p role="alert" className="p-3 text-xs text-[var(--destructive)]">
              {describeError(list.error, "Your work instructions could not be read.")}
            </p>
          ) : entries.length === 0 ? (
            <p className="p-3 text-xs text-[var(--muted-foreground)]">
              No saved instructions yet. A Loop uses the default until someone chooses another.
            </p>
          ) : (
            <ul aria-labelledby={headingId} className="divide-y divide-[var(--border)]">
              {entries.map((entry) => (
                <li key={entry.id} className="flex items-start gap-3 p-3">
                  <div className="min-w-0 flex-1">
                    <p className="break-words text-sm font-medium">{entry.name}</p>
                    <p className="mt-0.5 line-clamp-4 whitespace-pre-wrap break-words text-xs text-[var(--muted-foreground)]">
                      {entry.text}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    <Button
                      id={editId(entry.id)}
                      size="sm"
                      variant="secondary"
                      aria-label={`Edit ${entry.name}`}
                      onClick={() => actions.edit(entry)}
                    >
                      <Pencil size={13} /> Edit
                    </Button>
                    <Button
                      size="icon"
                      variant="ghost"
                      title="Delete instruction"
                      aria-label={`Delete ${entry.name}`}
                      onClick={() => actions.askDelete(entry)}
                    >
                      <Trash2 size={14} />
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {list.isSuccess ? (
        <p className="mt-2 text-xs text-[var(--muted-foreground)]">
          {entries.length} of {SAVED_WORK_INSTRUCTIONS_MAX} saved.
        </p>
      ) : null}

      {actions.editing ? (
        <WorkInstructionDialog
          initial={actions.editing}
          onSave={actions.save}
          onClose={actions.closeEditor}
        />
      ) : null}
      <ConfirmDialog
        question={
          actions.deleting
            ? {
                title: `Delete ${actions.deleting.name}?`,
                consequence:
                  "It leaves your list. A Loop that took it keeps its copy and goes on reading it.",
                confirmLabel: "Delete instruction",
              }
            : null
        }
        busy={actions.deletingBusy}
        onCancel={actions.cancelDelete}
        onConfirm={() =>
          actions.confirmDelete((id) =>
            removalFocus.remember(
              removalFocusTarget(
                entries.map((entry) => entry.id),
                id,
                editId,
                headingId,
              ),
            ),
          )
        }
        onCloseAutoFocus={removalFocus.onCloseAutoFocus}
      />
    </div>
  );
}
