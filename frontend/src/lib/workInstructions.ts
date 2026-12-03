import { ApiError } from "./api";
import { describeError } from "./describeError";

/** The server's limits (`services/loop_work_instruction.py`, `services/work_instructions.py`). */
export const WORK_INSTRUCTION_NAME_MAX = 60;
export const WORK_INSTRUCTION_TEXT_MAX = 1000;
/** The most saved instructions one person keeps; the list answer does not carry it. */
export const SAVED_WORK_INSTRUCTIONS_MAX = 20;

/** What a refused work instruction says, by the field it belongs to. */
export interface WorkInstructionProblems {
  name: string | null;
  text: string | null;
  /** What belongs to no field shown: a full list, a read-only Loop, a network error. */
  other: string | null;
}

function isRecord(value: unknown): value is Readonly<Record<string, unknown>> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The sentences of a `422 work_instruction_invalid`, paired with the fields they name. */
function invalidByField(details: unknown): Map<string, string[]> {
  const byField = new Map<string, string[]>();
  if (!isRecord(details)) return byField;
  const errors = Array.isArray(details.errors) ? details.errors : [];
  const fields = Array.isArray(details.fields) ? details.fields : [];
  errors.forEach((message: unknown, index) => {
    if (typeof message !== "string") return;
    const entry: unknown = fields[index];
    const field = isRecord(entry) && typeof entry.field === "string" ? entry.field : "other";
    byField.set(field, [...(byField.get(field) ?? []), message]);
  });
  return byField;
}

/**
 * Where a refusal of a work instruction is shown: the server's sentences of a `422
 * work_instruction_invalid` by the field each names, a taken name by the name, and the rest
 * (`fallback` when the error is not the API's) beside the form.
 */
export function workInstructionProblems(error: unknown, fallback: string): WorkInstructionProblems {
  if (error instanceof ApiError && error.code === "work_instruction_name_taken") {
    return { name: error.message, text: null, other: null };
  }
  if (error instanceof ApiError && error.code === "work_instruction_invalid") {
    const byField = invalidByField(error.details);
    const join = (field: string) => byField.get(field)?.join(" ") ?? null;
    const name = join("name");
    const text = join("text");
    const rest = [join("mode"), join("other")].filter((part) => part !== null).join(" ");
    const other = rest !== "" ? rest : name === null && text === null ? error.message : null;
    return { name, text, other };
  }
  return { name: null, text: null, other: describeError(error, fallback) };
}

/** "37 of 1000 characters": how much of a limit a field uses. */
export function charactersUsed(value: string, max: number): string {
  return `${value.length} of ${max} characters`;
}
