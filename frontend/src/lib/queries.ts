import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { keys } from "./queryKeys";
import { LIST_REFRESH_MS } from "./refresh";

export { keys };

/**
 * What the installation says about itself (`/meta`): the scopes a key may hold, a member's limits,
 * the attachment rules, whether the generated first password is still there. One query for every
 * place that reads it.
 */
export function useApiMeta() {
  return useQuery({ queryKey: keys.apiMeta, queryFn: () => api.meta(), staleTime: 5 * 60_000 });
}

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
    queryKey: keys.loopAgents(boardId, loopId),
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

/** The repositories boards may be about; the Repositories page and the board dialogs read it. */
export function useRepositories(enabled = true) {
  return useQuery({
    queryKey: keys.repositories,
    queryFn: () => api.listRepositories(),
    enabled,
    staleTime: 60_000,
  });
}

/** The agent access an administrator sees (every key) or a member sees (their own). */
export function useCredentials(isAdmin: boolean, enabled = true) {
  return useQuery({
    queryKey: keys.credentialList(isAdmin ? "all" : "mine"),
    queryFn: () => (isAdmin ? api.listCredentials() : api.listMyCredentials()),
    enabled,
  });
}

/** The installation's accounts; only an administrator asks for them. */
export function useUsers(enabled = true) {
  return useQuery({ queryKey: keys.users, queryFn: () => api.listUsers(), enabled });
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
