import { http } from "msw";
import type { LoopWorkInstruction, SavedWorkInstruction } from "@/lib/types";
import { apiPath, failure, ok } from "./envelope";
import { LOOP_PATH, NOW } from "./loops";
import { DEFAULT_INSTRUCTION, DEFAULT_TEXT } from "./workInstructionDefault";

/** One of the person's own saved instructions; `extra` replaces any field. */
export function savedInstruction(
  index: number,
  extra: Partial<SavedWorkInstruction> = {},
): SavedWorkInstruction {
  return {
    id: `wi-${index}`,
    name: `Instruction ${index}`,
    text: `Text of instruction ${index}.`,
    created_at: NOW,
    updated_at: NOW,
    ...extra,
  };
}

/** A 422 as the server words one problem of a work instruction. */
function invalid(field: "name" | "text", rule: string, message: string) {
  return failure(
    422,
    "work_instruction_invalid",
    `The work instruction does not keep its rules: ${message}`,
    { errors: [message], error_count: 1, fields: [{ field, rule }] },
  );
}

function textProblem(text: string) {
  const trimmed = text.trim();
  if (trimmed === "") {
    return invalid("text", "missing", "text: empty. Say how far the work goes in the repository.");
  }
  return trimmed.length > 1000
    ? invalid("text", "chars", `text: ${trimmed.length} characters, at most 1000.`)
    : null;
}

const byName = (left: SavedWorkInstruction, right: SavedWorkInstruction) =>
  left.name.localeCompare(right.name);

/**
 * The Loop's work instruction and the person's own saved ones, kept as the server keeps them: a
 * PUT replaces the Loop's (`422 work_instruction_invalid` for an empty text), the list is by name,
 * a taken name is `409 work_instruction_name_taken` and the 21st `409 work_instruction_limit`.
 * `state.loopWrites` and `state.savedWrites` are the bodies the handlers took.
 */
export function workInstructionHandlers(
  options: { loop?: LoopWorkInstruction; saved?: SavedWorkInstruction[] } = {},
) {
  const state = {
    loop: options.loop ?? DEFAULT_INSTRUCTION,
    saved: [...(options.saved ?? [])].sort(byName),
    loopWrites: [] as unknown[],
    savedWrites: [] as string[],
    next: 100,
  };
  const taken = (name: string, except: string | null) =>
    state.saved.some((entry) => entry.name === name.trim() && entry.id !== except);
  const handlers = [
    http.get(apiPath(`${LOOP_PATH}/work-instruction`), () => ok(state.loop)),
    http.put(apiPath(`${LOOP_PATH}/work-instruction`), async ({ request }) => {
      const body = (await request.json()) as { mode: string; name?: string; text?: string };
      state.loopWrites.push(body);
      if (body.mode === "default") {
        state.loop = DEFAULT_INSTRUCTION;
        return ok(state.loop);
      }
      const problem = textProblem(body.text ?? "");
      if (problem) return problem;
      const text = (body.text ?? "").trim();
      state.loop =
        body.mode === "custom"
          ? {
              mode: "custom",
              name: body.name ?? "",
              text,
              is_default: false,
              default_text: DEFAULT_TEXT,
            }
          : { mode: "temporary", name: null, text, is_default: false, default_text: DEFAULT_TEXT };
      return ok(state.loop);
    }),
    http.get(apiPath("/auth/work-instructions"), () => ok(state.saved)),
    http.post(apiPath("/auth/work-instructions"), async ({ request }) => {
      const body = (await request.json()) as { name: string; text: string };
      state.savedWrites.push(`POST ${body.name}`);
      if (state.saved.length >= 20) {
        return failure(
          409,
          "work_instruction_limit",
          `You already have ${state.saved.length} work instructions; delete one before saving another`,
          { limit: 20, count: state.saved.length },
        );
      }
      if (taken(body.name, null)) {
        return failure(
          409,
          "work_instruction_name_taken",
          "You already have a work instruction with this name",
          { name: body.name },
        );
      }
      const created = savedInstruction(state.next++, { name: body.name, text: body.text });
      state.saved = [...state.saved, created].sort(byName);
      return ok(created);
    }),
    http.patch(apiPath("/auth/work-instructions/:id"), async ({ request, params }) => {
      const body = (await request.json()) as { name?: string; text?: string };
      state.savedWrites.push(`PATCH ${String(params.id)}`);
      const found = state.saved.find((entry) => entry.id === params.id);
      if (!found) return failure(404, "work_instruction_not_found", "Work instruction not found");
      if (body.name !== undefined && taken(body.name, found.id)) {
        return failure(
          409,
          "work_instruction_name_taken",
          "You already have a work instruction with this name",
          { name: body.name },
        );
      }
      const changed = { ...found, ...body };
      state.saved = state.saved.map((entry) => (entry.id === found.id ? changed : entry));
      state.saved.sort(byName);
      return ok(changed);
    }),
    http.delete(apiPath("/auth/work-instructions/:id"), ({ params }) => {
      state.savedWrites.push(`DELETE ${String(params.id)}`);
      state.saved = state.saved.filter((entry) => entry.id !== params.id);
      return ok({ id: params.id, deleted: true });
    }),
  ];
  return { state, handlers };
}
