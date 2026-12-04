import type { Discussion, PrivateThreadInput } from "../types";
import { json, request } from "./client";

/** Private threads: follow-ups out of a question between named agents, keys and people. */
export const privateThreadsApi = {
  /**
   * Open a private thread out of the question `questionId`: the new thread, with the one who opens
   * it among its members. The question must be a thread on the board itself that is not private.
   */
  async createPrivateThread(
    boardId: string,
    questionId: string,
    payload: PrivateThreadInput,
  ): Promise<Discussion> {
    return json(
      await request<Discussion>(`/boards/${boardId}/discussions/${questionId}/private`, {
        method: "POST",
        body: payload,
      }),
    );
  },
};
