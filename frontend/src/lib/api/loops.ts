import type {
  BulkHumanConfirmationResult,
  ExecutionPolicy,
  Loop,
  LoopNote,
  LoopNotePage,
  LoopOverview,
  LoopSummaries,
  WaitingLoops,
} from "../types";
import { json, request, type QueryValue } from "./client";

/** Loops and their lifecycle. */
export const loopsApi = {
  async listLoops(
    boardId: string,
    params: { include_completed?: boolean; include_archived?: boolean } = {},
  ): Promise<Loop[]> {
    const query = new URLSearchParams(
      Object.entries<QueryValue>(params)
        .filter(([, value]) => value !== undefined)
        .map(([key, value]) => [key, String(value)]),
    );
    return json(await request<Loop[]>(`/boards/${boardId}/loops?${query.toString()}`));
  },

  /** Where each open Loop stands and who it waits for: one request a board. */
  async listLoopSummaries(boardId: string): Promise<LoopSummaries> {
    return json(await request<LoopSummaries>(`/boards/${boardId}/loop-summaries`));
  },

  /** What waits for a person across the boards in use: one request, however many boards. */
  async listWaitingLoops(): Promise<WaitingLoops> {
    return json(await request<WaitingLoops>("/loops/waiting"));
  },

  async createLoop(
    boardId: string,
    payload: {
      name: string;
      goal?: string;
      column_names?: string[];
      execution_policy?: ExecutionPolicy | undefined;
    },
  ): Promise<Loop> {
    return json(await request<Loop>(`/boards/${boardId}/loops`, { method: "POST", body: payload }));
  },

  async getLoop(boardId: string, loopId: string): Promise<Loop> {
    return json(await request<Loop>(`/boards/${boardId}/loops/${loopId}`));
  },

  /** One Loop as the worker tool `read_loop` gives it: one request, the server's own shape. */
  async getLoopOverview(boardId: string, loopId: string): Promise<LoopOverview> {
    return json(await request<LoopOverview>(`/boards/${boardId}/loops/${loopId}/overview`));
  },

  async updateLoop(
    boardId: string,
    loopId: string,
    payload: {
      version: number;
      name?: string;
      goal?: string;
      execution_policy?: ExecutionPolicy | undefined;
    },
  ): Promise<Loop> {
    return json(
      await request<Loop>(`/boards/${boardId}/loops/${loopId}`, {
        method: "PATCH",
        body: payload,
      }),
    );
  },

  async listNotes(boardId: string, loopId: string, limit = 200): Promise<LoopNotePage> {
    return json(
      await request<LoopNotePage>(`/boards/${boardId}/loops/${loopId}/notes?limit=${limit}`),
    );
  },

  async addNote(boardId: string, loopId: string, content: string): Promise<LoopNote> {
    return json(
      await request<LoopNote>(`/boards/${boardId}/loops/${loopId}/notes`, {
        method: "POST",
        body: { content },
      }),
    );
  },

  async cancelLoop(boardId: string, loopId: string, payload: { version: number; reason?: string }) {
    return json(
      await request<Loop>(`/boards/${boardId}/loops/${loopId}/cancel`, {
        method: "POST",
        body: payload,
      }),
    );
  },

  async confirmAllHumanTickets(
    boardId: string,
    loopId: string,
    payload: { note?: string; evidence?: string } = {},
  ): Promise<BulkHumanConfirmationResult> {
    return json(
      await request<BulkHumanConfirmationResult>(`/boards/${boardId}/loops/${loopId}/confirm-all`, {
        method: "POST",
        body: payload,
      }),
    );
  },
};
