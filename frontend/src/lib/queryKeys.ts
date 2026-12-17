import type {
  BoardListFilters,
  HistoryFilters,
  LogQuery,
  TicketSearchFilters,
  WhoseCredentials,
} from "./types";

/**
 * Every query key of the app, one place: a query, an invalidation and a cache write all take their
 * key from here (re-exported by `@/lib/queries`), so a prefix matches the keys it is meant to.
 */
export const keys = {
  me: ["me"] as const,
  apiMeta: ["api-meta"] as const,
  /** Every board list, whatever its filters: what a change to a board invalidates. */
  boardsPrefix: ["boards"] as const,
  boards: (filters: BoardListFilters) => ["boards", filters] as const,
  board: (boardId: string) => ["board", boardId] as const,
  /** The board of global threads (`GET /boards/global`), whose id the Discussions page lists by. */
  globalBoard: ["global-board"] as const,
  /** The board's change marker, which `useBoardChanges` asks for while a page of the board is open. */
  boardChanges: (boardId: string) => ["board-changes", boardId] as const,
  /** Every list of a board's Loops, their summaries included. */
  loopsPrefix: (boardId: string) => ["loops", boardId] as const,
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
  /** One run the Plan tab follows while it generates. */
  generationRun: (loopId: string, runId: string | null) =>
    ["generation-run", loopId, runId] as const,
  /** The agents a person prefers for a Loop's runs. */
  loopAgents: (boardId: string, loopId: string) => ["loop-agents", boardId, loopId] as const,
  /** Not followed by `useBoardChanges`: a person's draft is written over the revision it read. */
  referenceMaterial: (boardId: string) => ["reference-material", boardId] as const,
  /** Across the boards: the proposals that wait for a person ("Waits for you"). */
  referenceProposals: ["reference-proposals"] as const,
  history: (boardId: string, filters: HistoryFilters) => ["history", boardId, filters] as const,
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
  search: (boardId: string, loopId: string, filters: TicketSearchFilters) =>
    ["search", boardId, loopId, filters] as const,
  attachments: (boardId: string, cardId: string) => ["attachments", boardId, cardId] as const,
  labels: (boardId: string) => ["labels", boardId] as const,
  boardPeople: (boardId: string) => ["board-people", boardId] as const,
  askableAgents: (boardId: string) => ["board-agents", boardId] as const,
  activity: (boardId: string, entityId?: string) =>
    ["activity", boardId, entityId ?? "board"] as const,
  credentials: ["credentials"] as const,
  /** Every key (an administrator's view) or the person's own; under `credentials`. */
  credentialList: (whose: WhoseCredentials) => ["credentials", whose] as const,
  /** A key's history of permissions at one version; under `credentials`. */
  credentialHistory: (credentialId: string, version: number) =>
    ["credentials", "history", credentialId, version] as const,
  users: ["users"] as const,
  repositories: ["repositories"] as const,
  /** Every page of the installation's log. */
  logPrefix: ["log"] as const,
  log: (query: LogQuery) => ["log", query] as const,
  logSettings: ["log-settings"] as const,
  /** What the search box finds for a text. */
  find: (asked: string | null) => ["find", asked] as const,
  templates: ["templates"] as const,
  template: (templateId: string | undefined) => ["template", templateId] as const,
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
