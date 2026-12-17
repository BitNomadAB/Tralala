import type {
  AcceptImplementationInput,
  Card,
  GenerationPurpose,
  GenerationRun,
  LoopAgentPreferences,
  LoopApproval,
  LoopDocuments,
  LoopPlanView,
  LoopReadiness,
  PlanReviewInput,
  QaCycle,
  ScopeReset,
} from "../types";
import { json, request } from "./client";

/** A Loop's planning documents and reviews, its plan, generation runs, implementation and QA. */
export const loopWorkflowApi = {
  async getLoopDocuments(boardId: string, loopId: string): Promise<LoopDocuments> {
    return json(await request<LoopDocuments>(`/boards/${boardId}/loops/${loopId}/documents`));
  },

  async saveInfo(
    boardId: string,
    loopId: string,
    payload: { content: string; note?: string; expected_revision_id?: string | null },
  ): Promise<LoopDocuments> {
    return json(
      await request<LoopDocuments>(`/boards/${boardId}/loops/${loopId}/documents/info`, {
        method: "PUT",
        body: payload,
      }),
    );
  },

  async reviewAnalysis(
    boardId: string,
    loopId: string,
    payload: PlanReviewInput,
  ): Promise<LoopApproval> {
    return json(
      await request<LoopApproval>(`/boards/${boardId}/loops/${loopId}/reviews/analysis`, {
        method: "POST",
        body: payload,
      }),
    );
  },

  async reviewRoadmap(
    boardId: string,
    loopId: string,
    payload: PlanReviewInput,
  ): Promise<LoopApproval> {
    return json(
      await request<LoopApproval>(`/boards/${boardId}/loops/${loopId}/reviews/roadmap`, {
        method: "POST",
        body: payload,
      }),
    );
  },

  async resetScope(
    boardId: string,
    loopId: string,
    scope: "analysis" | "roadmap",
    payload: { version: number },
  ): Promise<ScopeReset> {
    return json(
      await request<ScopeReset>(`/boards/${boardId}/loops/${loopId}/reviews/${scope}/reset`, {
        method: "POST",
        body: payload,
      }),
    );
  },

  async getLoopPlan(boardId: string, loopId: string): Promise<LoopPlanView> {
    return json(await request<LoopPlanView>(`/boards/${boardId}/loops/${loopId}/plan`));
  },

  async getReadiness(boardId: string, loopId: string): Promise<LoopReadiness> {
    return json(await request<LoopReadiness>(`/boards/${boardId}/loops/${loopId}/readiness`));
  },

  /** A run for `purpose`; `instructions` is what a person adds to it (a RoadMap written again). */
  async startGeneration(
    boardId: string,
    loopId: string,
    purpose: GenerationPurpose,
    agentId?: string,
    instructions?: string,
  ): Promise<GenerationRun> {
    return json(
      await request<GenerationRun>(`/boards/${boardId}/loops/${loopId}/generation-runs`, {
        method: "POST",
        body: {
          purpose,
          ...(agentId ? { agent_id: agentId } : {}),
          ...(instructions ? { instructions } : {}),
        },
      }),
    );
  },

  async listGenerationRuns(boardId: string, loopId: string): Promise<GenerationRun[]> {
    return json(
      await request<GenerationRun[]>(`/boards/${boardId}/loops/${loopId}/generation-runs`),
    );
  },

  async getLoopAgents(boardId: string, loopId: string): Promise<LoopAgentPreferences> {
    return json(await request<LoopAgentPreferences>(`/boards/${boardId}/loops/${loopId}/agents`));
  },

  async setLoopAgents(
    boardId: string,
    loopId: string,
    payload: {
      analysis_agent_id?: string | null;
      roadmap_agent_id?: string | null;
      qa_agent_id?: string | null;
    },
  ): Promise<LoopAgentPreferences> {
    return json(
      await request<LoopAgentPreferences>(`/boards/${boardId}/loops/${loopId}/agents`, {
        method: "PUT",
        body: payload,
      }),
    );
  },

  async getGenerationRun(boardId: string, loopId: string, runId: string): Promise<GenerationRun> {
    return json(
      await request<GenerationRun>(`/boards/${boardId}/loops/${loopId}/generation-runs/${runId}`),
    );
  },

  /** Stops a queued or running run; a run that already finished is returned unchanged. */
  async cancelGenerationRun(
    boardId: string,
    loopId: string,
    runId: string,
  ): Promise<GenerationRun> {
    return json(
      await request<GenerationRun>(
        `/boards/${boardId}/loops/${loopId}/generation-runs/${runId}/cancel`,
        { method: "POST" },
      ),
    );
  },

  async acceptImplementation(
    boardId: string,
    loopId: string,
    payload: AcceptImplementationInput,
  ): Promise<Record<string, unknown>> {
    return json(
      await request<Record<string, unknown>>(`/boards/${boardId}/loops/${loopId}/completion`, {
        method: "POST",
        body: payload,
      }),
    );
  },

  async getQaCycle(boardId: string, loopId: string): Promise<QaCycle> {
    return json(await request<QaCycle>(`/boards/${boardId}/loops/${loopId}/qa`));
  },

  async submitQaResults(
    boardId: string,
    loopId: string,
    payload: { cycle_id: string; results: Record<string, string>[] },
  ): Promise<QaCycle> {
    return json(
      await request<QaCycle>(`/boards/${boardId}/loops/${loopId}/qa/results`, {
        method: "POST",
        body: payload,
      }),
    );
  },

  async decideQa(
    boardId: string,
    loopId: string,
    payload: {
      version: number;
      cycle_id: string;
      decision: "accepted" | "rejected";
      not_applicable_approvals?: string[];
      note?: string;
    },
  ): Promise<Record<string, unknown>> {
    return json(
      await request<Record<string, unknown>>(`/boards/${boardId}/loops/${loopId}/qa/decision`, {
        method: "POST",
        body: payload,
      }),
    );
  },

  async confirmHumanTicket(
    boardId: string,
    loopId: string,
    cardId: string,
    payload: { version: number; note?: string },
  ): Promise<Card> {
    return json(
      await request<Card>(`/boards/${boardId}/loops/${loopId}/cards/${cardId}/confirm`, {
        method: "POST",
        body: payload,
      }),
    );
  },
};
