import type { LoopWorkInstruction } from "@/lib/types";

/** The default text (`loop_work_instruction.DEFAULT_WORK_INSTRUCTION`). */
export const DEFAULT_TEXT =
  "Work on a branch of this Loop's own: build and commit there as far as you can, and do not merge it, push it or deploy it. Then go on with the other Loops that have Tickets assigned to you, each on a branch of its own.";

/** A Loop that holds the default, as the server answers it. */
export const DEFAULT_INSTRUCTION: LoopWorkInstruction = {
  mode: "default",
  name: null,
  text: DEFAULT_TEXT,
  is_default: true,
  default_text: DEFAULT_TEXT,
};
