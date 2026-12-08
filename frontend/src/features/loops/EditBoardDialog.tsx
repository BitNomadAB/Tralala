import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { HeldButton } from "@/components/ui/held-button";
import { Field, Input, Textarea } from "@/components/ui/input";
import { AgentPicker } from "@/features/boards/AgentPicker";
import { WithBoardChoices, type BoardFormPart } from "@/features/boards/BoardChoices";
import { BoardWorkflowModeField } from "@/features/boards/BoardWorkflowModeField";
import type { RepositoryPathsDrafts } from "@/features/boards/repositoryPaths";
import { RepositoryPicker } from "@/features/boards/RepositoryPicker";
import type { DefaultExecutionPolicy, WorkflowMode } from "@/lib/types";

/** The board's editable settings while the edit dialog is open. */
export interface BoardEditDraft {
  name: string;
  description: string;
  workflowMode: WorkflowMode;
  defaultExecutionPolicy: DefaultExecutionPolicy;
  repositoryIds: string[];
  /** The focus and exclude globs typed for each repository, by repository id. */
  repositoryPaths: RepositoryPathsDrafts;
  agentIds: string[];
}

/** The form's parts in order, for its placeholder: name, description, repositories, agents. */
const EDIT_BOARD_PARTS: readonly BoardFormPart[] = ["field", "text", "list", "list"];

/**
 * "Edit board": the name, the description and the repositories and agents the board is about. The
 * form is drawn once the repositories and agents it offers have answered, so Save appears where
 * it stays.
 */
export function EditBoardDialog({
  open,
  onOpenChange,
  draft,
  onDraftChange,
  saving,
  onSave,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  draft: BoardEditDraft;
  onDraftChange: (draft: BoardEditDraft) => void;
  saving: boolean;
  onSave: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Edit board"
        description="Name, description, and the code and agents this board is about."
      >
        <WithBoardChoices what="the board's choices" parts={EDIT_BOARD_PARTS}>
          {(choices) => (
            <form
              className="flex flex-col gap-3"
              onSubmit={(event) => {
                event.preventDefault();
                if (draft.name.trim()) onSave();
              }}
            >
              <Field label="Name" htmlFor="board-edit-name">
                <Input
                  id="board-edit-name"
                  value={draft.name}
                  onChange={(event) => onDraftChange({ ...draft, name: event.target.value })}
                  required
                  maxLength={200}
                />
              </Field>
              <Field label="Description" htmlFor="board-edit-description">
                <Textarea
                  id="board-edit-description"
                  value={draft.description}
                  onChange={(event) => onDraftChange({ ...draft, description: event.target.value })}
                  maxLength={20000}
                />
              </Field>
              <BoardWorkflowModeField
                workflowMode={draft.workflowMode}
                defaultExecutionPolicy={draft.defaultExecutionPolicy}
                onChange={(next) =>
                  onDraftChange({
                    ...draft,
                    workflowMode: next.workflowMode,
                    defaultExecutionPolicy: next.defaultExecutionPolicy,
                  })
                }
                disabled={saving}
                idPrefix="board-edit"
              />
              <RepositoryPicker
                choices={choices.repositories}
                selected={draft.repositoryIds}
                onChange={(repositoryIds) => onDraftChange({ ...draft, repositoryIds })}
                paths={draft.repositoryPaths}
                onPathsChange={(repositoryPaths) => onDraftChange({ ...draft, repositoryPaths })}
                disabled={saving}
              />
              <AgentPicker
                choices={choices.agents}
                selected={draft.agentIds}
                onChange={(agentIds) => onDraftChange({ ...draft, agentIds })}
                disabled={saving}
              />
              <div className="flex justify-end gap-2">
                <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
                  Cancel
                </Button>
                <HeldButton type="submit" held={saving} disabled={!draft.name.trim()}>
                  {saving ? "Saving…" : "Save board"}
                </HeldButton>
              </div>
            </form>
          )}
        </WithBoardChoices>
      </DialogContent>
    </Dialog>
  );
}
