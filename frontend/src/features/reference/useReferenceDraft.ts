import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useToast } from "@/components/ui/useToast";
import { api, ApiError } from "@/lib/api";
import { keys } from "@/lib/queries";
import type { ReferenceMaterial, ReferenceRevision } from "@/lib/types";

/** What a save refused with `409 document_stale` says; the person's text stays in the editor. */
export const STALE_MESSAGE =
  "Someone saved the reference material after you opened it. Your text is kept below: copy what you need, then load the newest version.";

/** The board's reference material: the current revision and the proposal that waits for a person. */
export function useReferenceMaterial(boardId: string) {
  return useQuery({
    queryKey: keys.referenceMaterial(boardId),
    queryFn: () => api.getReferenceMaterial(boardId),
    enabled: boardId !== "",
  });
}

/** A person's text and the revision they started it from. */
interface Edit {
  text: string;
  base: ReferenceRevision | null;
}

/**
 * Characters as the server counts them (code points), so the counter and the server's limit
 * agree on a text with emoji.
 */
export function characterCount(text: string): number {
  return Array.from(text).length;
}

/**
 * The editor's state. Until the person types, the editor shows the current revision and follows it
 * (a save or an approval changes it). From the first key on it holds the person's text and the
 * revision it was started from, which the save names (`expected_revision_id`): a revision saved by
 * someone else meanwhile makes the save `409 document_stale`, and the text stays until the person
 * loads the newest version.
 */
export function useReferenceDraft(boardId: string, material: ReferenceMaterial | undefined) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [edit, setEdit] = useState<Edit | null>(null);
  const current = material?.current ?? null;
  const base = edit ? edit.base : current;
  const text = edit ? edit.text : (current?.content ?? "");
  const changed = text !== (base?.content ?? "");

  const save = useMutation({
    mutationFn: () => api.saveReferenceMaterial(boardId, text, base?.id ?? null),
    onSuccess: (written) => {
      queryClient.setQueryData<ReferenceMaterial>(keys.referenceMaterial(boardId), written);
      setEdit(null);
      toast.push({ title: "Reference material saved", variant: "success" });
    },
  });
  const stale = save.error instanceof ApiError && save.error.code === "document_stale";

  return {
    text,
    base,
    changed,
    stale,
    saving: save.isPending,
    error: stale ? null : save.error,
    setText: (value: string) => {
      setEdit({ text: value, base });
    },
    save: () => {
      save.mutate();
    },
    /** Drops the person's text and reads the material again. */
    loadNewest: () => {
      setEdit(null);
      save.reset();
      void queryClient.invalidateQueries({ queryKey: keys.referenceMaterial(boardId) });
    },
  };
}
