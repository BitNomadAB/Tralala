import { useMutation } from "@tanstack/react-query";
import type { MenuItem } from "@/components/ui/menu";
import { useAnnounce } from "@/components/ui/useAnnounce";
import { useToast } from "@/components/ui/useToast";
import { isDoneName } from "@/features/cards/sendBack";
import { api } from "@/lib/api";
import { apiErrorDescription } from "@/lib/describeError";
import type { BoardList } from "@/lib/types";

const READ_ONLY = "The Loop is read-only";
const DONE = "A column named Done cannot be the review column";

/**
 * The column menu's review-column item: "Clear review column" on the Loop's review column, else
 * "Make review column", which moves the mark here from the column that had it. A column named Done
 * is never the review column (work is never sent back from it), so there the item stays in the
 * menu, unavailable, and says why; so does every item of a read-only Loop.
 */
export function reviewColumnItem(
  list: BoardList,
  readOnly: boolean,
  onSet: (isReview: boolean) => void,
): MenuItem {
  if (list.is_review) {
    return readOnly
      ? { label: "Clear review column", disabled: true, hint: READ_ONLY, onSelect: () => undefined }
      : {
          label: "Clear review column",
          hint: "Work can then not be sent back in this Loop",
          onSelect: () => onSet(false),
        };
  }
  const reason = readOnly ? READ_ONLY : isDoneName(list.name) ? DONE : null;
  return reason
    ? { label: "Make review column", disabled: true, hint: reason, onSelect: () => undefined }
    : {
        label: "Make review column",
        hint: "Work in this column can be sent back",
        onSelect: () => onSet(true),
      };
}

/**
 * Moves the Loop's review mark to a column or clears it (`PATCH .../lists/{id}` with
 * `is_review`); the server clears the column that had the mark. The columns are fetched again
 * either way, so a refused change shows what the server holds, and the toast says why.
 */
export function useReviewColumn(boardId: string, loopId: string, onListsChanged: () => void) {
  const toast = useToast();
  const announce = useAnnounce();
  const mutation = useMutation({
    mutationFn: ({ list, isReview }: { list: BoardList; isReview: boolean }) =>
      api.setReviewColumn({ boardId, loopId, listId: list.id }, isReview),
    onSuccess: (_, { list, isReview }) => {
      onListsChanged();
      announce(isReview ? `${list.name} is the review column` : "Review column cleared");
    },
    onError: (error) => {
      onListsChanged();
      toast.push({
        title: "Could not change the review column",
        description: apiErrorDescription(error),
        variant: "error",
      });
    },
  });
  return (list: BoardList, isReview: boolean) => {
    mutation.mutate({ list, isReview });
  };
}
