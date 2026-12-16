import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { LIST_REFRESH_MS } from "./refresh";

export const keys = {
  me: ["me"] as const,
  boards: (filters: Record<string, string | number | undefined>) => ["boards", filters] as const,
  board: (boardId: string) => ["board", boardId] as const,
  /** The board of global threads (`GET /boards/global`), whose id the Discussions page lists by. */
  globalBoard: ["global-board"] as const,
  /** The board's change marker, which `useBoardChanges` asks for while a page of the board is open. */
  boardChanges: (boardId: string) => ["board-changes", boardId] as const,
  loops: (boardId: string, includeCompleted = false) =>
    ["loops", boardId, includeCompleted] as const,
  /** Under `["loops", boardId]`, so every invalidation of a board's Loops refreshes it too. */
  loopSummaries: (boardId: string) => ["loops", boardId, "summaries"] as const,
  /**
   * Across the boards: the Loops that wait for a person ("Waits for you"). Whatever refreshes a
   * board's Loop summaries refreshes it too.
   */
  waitingLoops: ["waiting-loops"] as const,
  loop: (boardId: string, loopId: string) => ["loop", boardId, loopId] as const,
  loopDocuments: (boardId: string, loopId: string) => ["loop-documents", boardId, loopId] as const,
  loopPlan: (boardId: string, loopId: string) => ["loop-plan", boardId, loopId] as const,
  readiness: (boardId: string, loopId: string) => ["readiness", boardId, loopId] as const,
  notes: (boardId: string, loopId: string) => ["notes", boardId, loopId] as const,
  qa: (boardId: string, loopId: string) => ["qa", boardId, loopId] as const,
  pocDecisions: (boardId: string, loopId: string) => ["poc-decisions", boardId, loopId] as const,
  loopStops: (boardId: string, loopId: string) => ["loop-stops", boardId, loopId] as const,
  loopWorkInstruction: (boardId: string, loopId: string) =>
    ["loop-work-instruction", boardId, loopId] as const,
  /** The signed-in person's own saved work instructions. */
  workInstructions: ["work-instructions"] as const,
  generationRuns: (boardId: string, loopId: string) =>
    ["generation-runs", boardId, loopId] as const,
  /** Not followed by `useBoardChanges`: a person's draft is written over the revision it read. */
  referenceMaterial: (boardId: string) => ["reference-material", boardId] as const,
  /** Across the boards: the proposals that wait for a person ("Waits for you"). */
  referenceProposals: ["reference-proposals"] as const,
  history: (boardId: string, params: Record<string, unknown>) =>
    ["history", boardId, params] as const,
  historyRecord: (boardId: string, historyId: string) =>
    ["history-record", boardId, historyId] as const,
  lists: (boardId: string, loopId: string) => ["lists", boardId, loopId] as const,
  listCards: (boardId: string, loopId: string, listId: string, limit: number) =>
    ["cards", boardId, loopId, listId, limit] as const,
  loopCardsPrefix: (boardId: string, loopId: string) => ["cards", boardId, loopId] as const,
  /** Under the Loop's cards, so whatever refreshes the Kanban's columns refreshes it too. */
  openCards: (boardId: string, loopId: string) => ["cards", boardId, loopId, "open"] as const,
  boardCardsPrefix: (boardId: string) => ["cards", boardId] as const,
  card: (boardId: string, loopId: string, cardId: string) =>
    ["card", boardId, loopId, cardId] as const,
  /** Every Ticket view of a Loop: completing one Ticket changes what holds another up. */
  loopCardViews: (boardId: string, loopId: string) => ["card", boardId, loopId] as const,
  cardNotes: (boardId: string, loopId: string, cardId: string) =>
    ["card-notes", boardId, loopId, cardId] as const,
  mentions: (boardId: string, loopId: string, cardId: string) =>
    ["mentions", boardId, loopId, cardId] as const,
  search: (boardId: string, loopId: string, params: Record<string, unknown>) =>
    ["search", boardId, loopId, params] as const,
  attachments: (boardId: string, cardId: string) => ["attachments", boardId, cardId] as const,
  labels: (boardId: string) => ["labels", boardId] as const,
  boardPeople: (boardId: string) => ["board-people", boardId] as const,
  askableAgents: (boardId: string) => ["board-agents", boardId] as const,
  activity: (boardId: string, entityId?: string) =>
    ["activity", boardId, entityId ?? "board"] as const,
  credentials: ["credentials"] as const,
  templates: ["templates"] as const,
  roleTemplates: ["role-templates"] as const,
  roleTemplate: (roleId: string) => ["role-template", roleId] as const,
  agents: ["agents"] as const,
  agentDirectory: ["agent-directory"] as const,
  agent: (agentId: string) => ["agent", agentId] as const,
  discussionInbox: ["discussion-inbox"] as const,
  discussions: (boardId: string) => ["discussions", boardId] as const,
  /** Under `["discussions", boardId]`, so a board's thread events refresh the Ticket's tab too. */
  ticketDiscussions: (boardId: string, cardId: string) =>
    ["discussions", boardId, "card", cardId] as const,
  /** The board's own threads, open or closed; under `["discussions", boardId]` as well. */
  boardDiscussions: (boardId: string, state: "open" | "closed") =>
    ["discussions", boardId, "board", state] as const,
  discussion: (boardId: string, discussionId: string) =>
    ["discussion", boardId, discussionId] as const,
  /** Under the thread's key, so invalidating the thread refetches its events too. */
  discussionEvents: (boardId: string, discussionId: string) =>
    ["discussion", boardId, discussionId, "events"] as const,
};

/**
 * The boards, as the dashboard lists them. It refetches every 30 s while the tab is visible, so a
 * board made, renamed or archived elsewhere shows without Refresh.
 */
export function useBoards(filters: {
  q?: string | undefined;
  status?: string | undefined;
  sort?: string;
  order?: string;
  limit?: number;
}) {
  return useQuery({
    queryKey: keys.boards(filters),
    queryFn: () => api.listBoards(filters),
    refetchInterval: LIST_REFRESH_MS,
    // A new search or filter keeps the boards found until its own answer comes: the grid does not
    // empty on every key the person types.
    placeholderData: keepPreviousData,
  });
}

export function useBoard(boardId: string) {
  return useQuery({
    queryKey: keys.board(boardId),
    queryFn: () => api.getBoard(boardId),
    enabled: Boolean(boardId),
  });
}

export function useLists(boardId: string, loopId: string) {
  return useQuery({
    queryKey: keys.lists(boardId, loopId),
    queryFn: () => api.listLists(boardId, loopId),
    enabled: Boolean(boardId && loopId),
  });
}

export function useListCards(boardId: string, loopId: string, listId: string, limit: number) {
  return useQuery({
    queryKey: keys.listCards(boardId, loopId, listId, limit),
    queryFn: () => api.listCards(boardId, loopId, { list_id: listId, limit }),
    enabled: Boolean(boardId && loopId && listId),
  });
}

/** The most Tickets one request lists (the server's page limit). */
const OPEN_CARDS_LIMIT = 200;

/**
 * The Loop's Tickets that are not completed, archived ones included: what holds a blocked Ticket
 * up is found among them. Read while `enabled`.
 */
export function useOpenCards(boardId: string, loopId: string, enabled = true) {
  return useQuery({
    queryKey: keys.openCards(boardId, loopId),
    queryFn: () =>
      api.listCards(boardId, loopId, {
        completed: false,
        include_archived: true,
        limit: OPEN_CARDS_LIMIT,
      }),
    enabled: enabled && Boolean(boardId && loopId),
  });
}

export function useLoops(boardId: string, includeCompleted = false) {
  return useQuery({
    queryKey: keys.loops(boardId, includeCompleted),
    queryFn: () => api.listLoops(boardId, { include_completed: includeCompleted }),
    enabled: Boolean(boardId),
  });
}

export function useLoopSummaries(boardId: string, enabled = true) {
  return useQuery({
    queryKey: keys.loopSummaries(boardId),
    queryFn: () => api.listLoopSummaries(boardId),
    enabled: enabled && Boolean(boardId),
  });
}

/** What waits for a person across the boards in use, asked again every 30 s while visible. */
export function useWaitingLoops() {
  return useQuery({
    queryKey: keys.waitingLoops,
    queryFn: () => api.listWaitingLoops(),
    refetchInterval: LIST_REFRESH_MS,
  });
}

export function useLoop(boardId: string, loopId: string) {
  return useQuery({
    queryKey: keys.loop(boardId, loopId),
    queryFn: () => api.getLoop(boardId, loopId),
    enabled: Boolean(boardId && loopId),
  });
}

export function useLoopNotes(boardId: string, loopId: string, enabled = true) {
  return useQuery({
    queryKey: keys.notes(boardId, loopId),
    queryFn: () => api.listNotes(boardId, loopId),
    enabled: enabled && Boolean(boardId && loopId),
  });
}

export function useLoopDocuments(boardId: string, loopId: string) {
  return useQuery({
    queryKey: keys.loopDocuments(boardId, loopId),
    queryFn: () => api.getLoopDocuments(boardId, loopId),
    enabled: Boolean(boardId && loopId),
  });
}

export function useLoopPlan(boardId: string, loopId: string) {
  return useQuery({
    queryKey: keys.loopPlan(boardId, loopId),
    queryFn: () => api.getLoopPlan(boardId, loopId),
    enabled: Boolean(boardId && loopId),
  });
}

export function useLoopAgents(boardId: string, loopId: string) {
  return useQuery({
    queryKey: ["loop-agents", boardId, loopId],
    queryFn: () => api.getLoopAgents(boardId, loopId),
  });
}

export function useReadiness(boardId: string, loopId: string) {
  return useQuery({
    queryKey: keys.readiness(boardId, loopId),
    queryFn: () => api.getReadiness(boardId, loopId),
    enabled: Boolean(boardId && loopId),
  });
}

export function useQaCycle(boardId: string, loopId: string, enabled = true) {
  return useQuery({
    queryKey: keys.qa(boardId, loopId),
    queryFn: () => api.getQaCycle(boardId, loopId),
    refetchInterval: (query) => (query.state.data?.status === "pending" ? 5000 : false),
    enabled: Boolean(boardId && loopId) && enabled,
  });
}

/** The Loop's POC decisions in the server's review order, read while `enabled`. */
export function usePocDecisions(boardId: string, loopId: string, enabled = true) {
  return useQuery({
    queryKey: keys.pocDecisions(boardId, loopId),
    queryFn: () => api.listPocDecisions(boardId, loopId),
    enabled: enabled && Boolean(boardId && loopId),
  });
}

/** The Loop's stop list, read while `enabled`. */
export function useLoopStops(boardId: string, loopId: string, enabled = true) {
  return useQuery({
    queryKey: keys.loopStops(boardId, loopId),
    queryFn: () => api.getLoopStops(boardId, loopId),
    enabled: enabled && Boolean(boardId && loopId),
  });
}

/** The Loop's work instruction, read while `enabled`. */
export function useLoopWorkInstruction(boardId: string, loopId: string, enabled = true) {
  return useQuery({
    queryKey: keys.loopWorkInstruction(boardId, loopId),
    queryFn: () => api.getLoopWorkInstruction(boardId, loopId),
    enabled: enabled && Boolean(boardId && loopId),
  });
}

/** The signed-in person's own saved work instructions, by name; read while `enabled`. */
export function useWorkInstructions(enabled = true) {
  return useQuery({
    queryKey: keys.workInstructions,
    queryFn: () => api.listWorkInstructions(),
    enabled,
  });
}

export function useHistory(
  boardId: string,
  params: {
    q?: string | undefined;
    source_kind?: string | undefined;
    qa_status?: string | undefined;
  },
) {
  return useQuery({
    queryKey: keys.history(boardId, params),
    queryFn: () => api.searchHistory(boardId, { ...params, limit: 100 }),
    enabled: Boolean(boardId),
    // A new search keeps the records found until its own answer comes: the list does not fall back
    // to its placeholder on every key the person types.
    placeholderData: keepPreviousData,
  });
}

export function useLabels(boardId: string) {
  return useQuery({
    queryKey: keys.labels(boardId),
    queryFn: () => api.listLabels(boardId),
    enabled: Boolean(boardId),
  });
}

export function useBoardPeople(boardId: string) {
  return useQuery({
    queryKey: keys.boardPeople(boardId),
    queryFn: () => api.listBoardPeople(boardId),
    enabled: Boolean(boardId),
  });
}

/** The agents "Ask the agents" offers, read when `enabled` (the dialog is open). */
export function useAskableAgents(boardId: string, enabled = true) {
  return useQuery({
    queryKey: keys.askableAgents(boardId),
    queryFn: () => api.listAskableAgents(boardId),
    enabled: Boolean(boardId) && enabled,
  });
}

export function useTemplates() {
  return useQuery({
    queryKey: keys.templates,
    queryFn: () => api.listTemplates(),
  });
}

export function useRoleTemplates() {
  return useQuery({
    queryKey: keys.roleTemplates,
    queryFn: () => api.listRoleTemplates(),
  });
}

export function useRoleTemplate(roleId: string) {
  return useQuery({
    queryKey: keys.roleTemplate(roleId),
    queryFn: () => api.getRoleTemplate(roleId),
    enabled: Boolean(roleId) && roleId !== "new",
  });
}

export function useAgents() {
  return useQuery({
    queryKey: keys.agents,
    queryFn: () => api.listAgents(),
  });
}

export function useAgent(agentId: string) {
  return useQuery({
    queryKey: keys.agent(agentId),
    queryFn: () => api.getAgent(agentId),
    enabled: Boolean(agentId) && agentId !== "new",
  });
}

export function useActivity(boardId: string, entityId?: string) {
  return useQuery({
    queryKey: keys.activity(boardId, entityId),
    queryFn: () => api.listActivity(boardId, { entity_id: entityId, limit: 50 }),
    enabled: Boolean(boardId),
  });
}

/**
 * The Discussions inbox across every board, shared by the Discussions page and the dashboard's
 * "Waits for you". It refetches every 30 s while the tab is visible; a discussion's events
 * invalidate it as well.
 */
export function useDiscussionInbox() {
  return useQuery({
    queryKey: keys.discussionInbox,
    queryFn: () => api.discussionInbox(),
    refetchInterval: LIST_REFRESH_MS,
  });
}
