import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys, useLoopWorkInstruction, useWorkInstructions } from "@/lib/queries";
import type {
  LoopWorkInstruction,
  LoopWorkInstructionChoice,
  SavedWorkInstruction,
} from "@/lib/types";
import { workInstructionProblems, type WorkInstructionProblems } from "@/lib/workInstructions";

/** The Select's values besides `saved:<id>`, one for each of the person's saved instructions. */
export const DEFAULT_VALUE = "default";
export const TEMPORARY_VALUE = "temporary";
/** A custom instruction the Loop holds that matches none of the reader's own saved ones. */
export const KEPT_VALUE = "kept";
export const savedValue = (id: string): string => `saved:${id}`;

const NO_PROBLEMS: WorkInstructionProblems = { name: null, text: null, other: null };

/** The saved instruction whose name and text the Loop holds, if the reader has one. */
function matchingSaved(
  held: LoopWorkInstruction,
  saved: readonly SavedWorkInstruction[],
): SavedWorkInstruction | undefined {
  if (held.mode !== "custom") return undefined;
  return saved.find((entry) => entry.name === held.name && entry.text === held.text);
}

/** The Select's value for what the Loop holds. */
export function heldValue(
  held: LoopWorkInstruction,
  saved: readonly SavedWorkInstruction[],
): string {
  if (held.mode === "default") return DEFAULT_VALUE;
  if (held.mode === "temporary") return TEMPORARY_VALUE;
  const match = matchingSaved(held, saved);
  return match ? savedValue(match.id) : KEPT_VALUE;
}

/** The mode in words: `Default`, the custom instruction's name, or `Temporary`. */
export function modeLabel(held: LoopWorkInstruction): string {
  if (held.mode === "custom") return held.name ?? "Custom";
  return held.mode === "temporary" ? "Temporary" : "Default";
}

/**
 * The Loop's work instruction and what a person is choosing for it. A Select change to Default or
 * a saved instruction is the decision and saves at once (`pending` until the server answers, then
 * back to what the Loop holds on a refusal); Temporary opens a `draft` that only Save sends.
 * `onDraftClosed` runs once a draft is saved or cancelled, to hand the focus back.
 */
export function useWorkInstructionChoice(
  boardId: string,
  loopId: string,
  canEdit: boolean,
  onDraftClosed: () => void,
) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const instruction = useLoopWorkInstruction(boardId, loopId);
  const savedList = useWorkInstructions(canEdit);
  const saved = savedList.data ?? [];
  const held = instruction.data;
  const [pending, setPending] = useState<string | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const [problems, setProblems] = useState<WorkInstructionProblems>(NO_PROBLEMS);
  // The default text is known only from an answer that held it; kept for Temporary's placeholder.
  const [defaultText, setDefaultText] = useState<string | null>(null);
  if (held?.is_default && held.text !== defaultText) setDefaultText(held.text);

  const save = useMutation({
    mutationFn: (choice: LoopWorkInstructionChoice) =>
      api.saveLoopWorkInstruction(boardId, loopId, choice),
    onSuccess: (answer) => {
      queryClient.setQueryData<LoopWorkInstruction>(
        keys.loopWorkInstruction(boardId, loopId),
        answer,
      );
      setPending(null);
      setDraft(null);
      setProblems(NO_PROBLEMS);
      toast.push({ title: "Work instruction saved", variant: "success" });
    },
  });

  function choose(value: string) {
    if (!held || save.isPending) return;
    setProblems(NO_PROBLEMS);
    if (value === TEMPORARY_VALUE) {
      setDraft(held.mode === "temporary" ? held.text : "");
      return;
    }
    setDraft(null);
    if (value === heldValue(held, saved)) return;
    const entry = saved.find((item) => savedValue(item.id) === value);
    const choice: LoopWorkInstructionChoice | null =
      value === DEFAULT_VALUE
        ? { mode: "default" }
        : entry
          ? { mode: "custom", name: entry.name, text: entry.text }
          : null;
    if (choice === null) return;
    setPending(value);
    save.mutate(choice, {
      onError: (error) => {
        setPending(null);
        toast.push({
          title: "The work instruction was not saved",
          description: describeError(error, "Please try again."),
          variant: "error",
        });
      },
    });
  }

  function saveDraft() {
    if (draft === null) return;
    setProblems(NO_PROBLEMS);
    save.mutate(
      { mode: "temporary", text: draft },
      {
        onSuccess: onDraftClosed,
        onError: (error) => {
          setProblems(workInstructionProblems(error, "The work instruction was not saved."));
        },
      },
    );
  }

  function cancelDraft() {
    setDraft(null);
    setProblems(NO_PROBLEMS);
    onDraftClosed();
  }

  const value = !held
    ? DEFAULT_VALUE
    : draft !== null
      ? TEMPORARY_VALUE
      : (pending ?? heldValue(held, saved));
  const pendingEntry = saved.find((item) => savedValue(item.id) === pending);
  /** The text under the Select: the choice being saved, else what the Loop holds. */
  const shownText =
    pending === DEFAULT_VALUE ? defaultText : pendingEntry ? pendingEntry.text : held?.text;

  return {
    instruction,
    savedList,
    saved,
    held,
    value,
    shownText: shownText ?? null,
    defaultText,
    draft,
    setDraft,
    problems,
    saving: save.isPending,
    choose,
    saveDraft,
    cancelDraft,
  };
}
