import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useToast } from "@/components/ui/useToast";
import type { Confirmation } from "@/features/settings/ConfirmDialog";
import { api } from "@/lib/api";
import { describeError, fieldErrors } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import type { Discussion, DiscussionRef } from "@/lib/types";

export const DELETE_DISCUSSION_QUESTION: Confirmation = {
  title: "Delete this discussion?",
  consequence:
    "The thread disappears from lists, search and notices. Any private follow-up threads under it are removed too.",
  confirmLabel: "Delete discussion",
};

export const DELETE_MESSAGE_QUESTION: Confirmation = {
  title: "Delete this comment?",
  consequence: "The comment is removed from the thread.",
  confirmLabel: "Delete comment",
};

/** Why editing or deleting the thread is disabled, or null when allowed. */
export function modifyBlockedReason(discussion: Discussion, busy: boolean): string | null {
  if (busy) return "Saving changes…";
  if (discussion.run_state === "running" || discussion.run_state === "paused") {
    return "Stop the active run before changing this discussion";
  }
  if (discussion.status === "approved" || discussion.status === "vetoed") {
    return "A decided discussion cannot be changed or deleted";
  }
  return null;
}

/**
 * Editing and soft-deleting one discussion thread and its messages. `invalidate` reads the thread
 * again after a change; `onDeleted` runs once the thread is deleted.
 */
export function useDiscussionEditing(
  boardId: string,
  discussionId: string,
  { invalidate, onDeleted }: { invalidate: () => void; onDeleted: () => void },
) {
  const queryClient = useQueryClient();
  const thread: DiscussionRef = { boardId, discussionId };
  const toast = useToast();
  const [editOpen, setEditOpen] = useState(false);
  const [deleteAsking, setDeleteAsking] = useState(false);
  const [deletingMessageId, setDeletingMessageId] = useState<string | null>(null);

  const settle = (saved: Discussion) => {
    queryClient.setQueryData<Discussion>(keys.discussion(boardId, discussionId), saved);
    invalidate();
  };

  const editThread = useMutation({
    mutationFn: (payload: { title: string; goal: string }) =>
      api.editDiscussion(boardId, discussionId, payload),
    onSuccess: (saved) => {
      settle(saved);
      setEditOpen(false);
      toast.push({ title: "Discussion updated", variant: "success" });
    },
    onError: (error: Error) => {
      // A refusal that names a field shows under it in the dialog (`saveEdit`'s `onRefused`).
      if (fieldErrors(error).some(({ field }) => field === "title" || field === "goal")) return;
      toast.push({
        title: "Could not update the discussion",
        description: describeError(error, undefined),
        variant: "error",
      });
    },
  });

  const deleteThread = useMutation({
    mutationFn: () => api.deleteDiscussion(boardId, discussionId),
    onSuccess: () => {
      setDeleteAsking(false);
      queryClient.removeQueries({ queryKey: keys.discussion(boardId, discussionId) });
      void queryClient.invalidateQueries({ queryKey: keys.discussions(boardId) });
      void queryClient.invalidateQueries({ queryKey: keys.discussionInbox });
      toast.push({ title: "Discussion deleted", variant: "success" });
      onDeleted();
    },
    onError: (error: Error) => {
      setDeleteAsking(false);
      toast.push({
        title: "Could not delete the discussion",
        description: describeError(error, undefined),
        variant: "error",
      });
    },
  });

  const editMessage = useMutation({
    mutationFn: ({ messageId, content }: { messageId: string; content: string }) =>
      api.editDiscussionMessage(thread, messageId, { content }),
    onSuccess: settle,
    onError: (error: Error) => {
      toast.push({
        title: "Could not update the comment",
        description: describeError(error, undefined),
        variant: "error",
      });
    },
  });

  const deleteMessage = useMutation({
    mutationFn: (messageId: string) => api.deleteDiscussionMessage(thread, messageId),
    onSuccess: (saved) => {
      setDeletingMessageId(null);
      settle(saved);
    },
    onError: (error: Error) => {
      setDeletingMessageId(null);
      toast.push({
        title: "Could not delete the comment",
        description: describeError(error, undefined),
        variant: "error",
      });
    },
  });

  return {
    editOpen,
    openEdit: () => {
      setEditOpen(true);
    },
    closeEdit: () => {
      setEditOpen(false);
    },
    saveEdit: (title: string, goal: string, onRefused?: (error: Error) => void) => {
      editThread.mutate({ title, goal }, { onError: (error) => onRefused?.(error) });
    },
    savingEdit: editThread.isPending,
    deleteAsking,
    askDelete: () => {
      setDeleteAsking(true);
    },
    cancelDelete: () => {
      setDeleteAsking(false);
    },
    confirmDelete: () => {
      deleteThread.mutate();
    },
    deleting: deleteThread.isPending,
    deletingMessageId,
    askDeleteMessage: (messageId: string) => {
      setDeletingMessageId(messageId);
    },
    cancelDeleteMessage: () => {
      setDeletingMessageId(null);
    },
    confirmDeleteMessage: () => {
      if (deletingMessageId) deleteMessage.mutate(deletingMessageId);
    },
    saveMessage: (messageId: string, content: string, onDone?: () => void) => {
      editMessage.mutate(
        { messageId, content },
        {
          onSuccess: () => {
            onDone?.();
          },
        },
      );
    },
    savingMessage: editMessage.isPending,
    deletingMessage: deleteMessage.isPending,
    busy: editThread.isPending || deleteThread.isPending,
  };
}

export type DiscussionEditing = ReturnType<typeof useDiscussionEditing>;
