import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import type { SavedWorkInstruction } from "@/lib/types";
import type { WorkInstructionDraft } from "./WorkInstructionDialog";

/**
 * What the Work instructions card does: the dialog's draft (a new instruction or one being
 * edited), the instruction a person is asked about before it is deleted, and the requests. Every
 * change refetches the list, which the Loop's Select reads too, so it shows there without a reload.
 */
export function useWorkInstructionActions() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState<WorkInstructionDraft | null>(null);
  const [deleting, setDeleting] = useState<SavedWorkInstruction | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: keys.workInstructions });

  const save = useMutation({
    mutationFn: ({ id, name, text }: WorkInstructionDraft) =>
      id === null
        ? api.createWorkInstruction({ name, text })
        : api.updateWorkInstruction(id, { name, text }),
    onSuccess: async () => {
      await refresh();
      setEditing(null);
      toast.push({ title: "Work instruction saved", variant: "success" });
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.deleteWorkInstruction(id),
    onSuccess: async () => {
      await refresh();
      toast.push({ title: "Work instruction deleted", variant: "success" });
    },
    onError: (error) => {
      setDeleting(null);
      toast.push({
        title: "The work instruction was not deleted",
        description: describeError(error, "Please try again."),
        variant: "error",
      });
    },
  });

  return {
    editing,
    deleting,
    deletingBusy: remove.isPending ? "Deleting…" : null,
    add: () => {
      setEditing({ id: null, name: "", text: "" });
    },
    edit: (entry: SavedWorkInstruction) => {
      setEditing({ id: entry.id, name: entry.name, text: entry.text });
    },
    closeEditor: () => {
      setEditing(null);
    },
    save: (draft: WorkInstructionDraft) => save.mutateAsync(draft),
    askDelete: setDeleting,
    cancelDelete: () => {
      setDeleting(null);
    },
    confirmDelete: (onDeleted: (id: string) => void) => {
      if (!deleting) return;
      const id = deleting.id;
      // Where focus goes is remembered before the dialog closes, so its close sends it there.
      remove.mutate(id, {
        onSuccess: () => {
          onDeleted(id);
          setDeleting(null);
        },
      });
    },
  };
}
