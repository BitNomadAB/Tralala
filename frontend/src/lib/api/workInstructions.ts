import type {
  LoopWorkInstruction,
  LoopWorkInstructionChoice,
  SavedWorkInstruction,
  SavedWorkInstructionDeleted,
  SavedWorkInstructionPayload,
} from "../types";
import { json, request } from "./client";

const loopInstructionPath = (boardId: string, loopId: string): string =>
  `/boards/${encodeURIComponent(boardId)}/loops/${encodeURIComponent(loopId)}/work-instruction`;

const SAVED = "/auth/work-instructions";

/**
 * A Loop's work instruction and the signed-in person's own saved ones. Choosing a Loop's
 * instruction and keeping the list are a person's acts (`403 human_action_required` for a key); a
 * read-only Loop is `409 loop_read_only`. A name or a text breaking its limits is `422
 * work_instruction_invalid` naming each field; a name already in the person's list is `409
 * work_instruction_name_taken`, a full list `409 work_instruction_limit`.
 */
export const workInstructionsApi = {
  async getLoopWorkInstruction(boardId: string, loopId: string): Promise<LoopWorkInstruction> {
    return json(await request<LoopWorkInstruction>(loopInstructionPath(boardId, loopId)));
  },

  async saveLoopWorkInstruction(
    boardId: string,
    loopId: string,
    choice: LoopWorkInstructionChoice,
  ): Promise<LoopWorkInstruction> {
    return json(
      await request<LoopWorkInstruction>(loopInstructionPath(boardId, loopId), {
        method: "PUT",
        body: choice,
      }),
    );
  },

  async listWorkInstructions(): Promise<SavedWorkInstruction[]> {
    return json(await request<SavedWorkInstruction[]>(SAVED));
  },

  async createWorkInstruction(payload: SavedWorkInstructionPayload): Promise<SavedWorkInstruction> {
    return json(await request<SavedWorkInstruction>(SAVED, { method: "POST", body: payload }));
  },

  async updateWorkInstruction(
    instructionId: string,
    payload: Partial<SavedWorkInstructionPayload>,
  ): Promise<SavedWorkInstruction> {
    return json(
      await request<SavedWorkInstruction>(`${SAVED}/${encodeURIComponent(instructionId)}`, {
        method: "PATCH",
        body: payload,
      }),
    );
  },

  async deleteWorkInstruction(instructionId: string): Promise<SavedWorkInstructionDeleted> {
    return json(
      await request<SavedWorkInstructionDeleted>(`${SAVED}/${encodeURIComponent(instructionId)}`, {
        method: "DELETE",
      }),
    );
  },
};
