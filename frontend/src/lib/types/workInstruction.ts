/**
 * How far a coding agent's work on a Loop goes in the repository (a branch, a merge, a push, a
 * deploy): the default, one of a person's own saved instructions (`custom`), or a text written for
 * this Loop alone (`temporary`).
 */
export type WorkInstructionMode = "default" | "custom" | "temporary";

/**
 * A Loop's work instruction. `name` only for `custom`; `text` is the default text while
 * `is_default`, and `default_text` is the default text whatever the Loop holds. The Loop holds a
 * copy of a saved instruction's name and text, never a link to it.
 */
export interface LoopWorkInstruction {
  mode: WorkInstructionMode;
  name: string | null;
  text: string;
  is_default: boolean;
  default_text: string;
}

/** What a person chooses for a Loop. */
export type LoopWorkInstructionChoice =
  | { mode: "default" }
  | { mode: "custom"; name: string; text: string }
  | { mode: "temporary"; text: string };

/** One of the signed-in person's own saved work instructions. */
export interface SavedWorkInstruction {
  id: string;
  name: string;
  text: string;
  created_at: string;
  updated_at: string;
}

/** A new saved instruction, or the new name and text of one. */
export interface SavedWorkInstructionPayload {
  name: string;
  text: string;
}

export interface SavedWorkInstructionDeleted {
  id: string;
  deleted: boolean;
}
