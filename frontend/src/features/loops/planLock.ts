import type { GenerationPurpose, GenerationRun } from "@/lib/types";
import { FOR_PEOPLE_PURPOSE, type PlanScope, type PlanTab } from "./loopUi";

/**
 * Why a scope's document area is locked: a board agent writes the version for AI (`technical`), or
 * rewrites it as the brief for people (`for_people`). Nothing in it can be reviewed meanwhile.
 */
export type PlanLockPhase = "technical" | "for_people";

/** The line that says which of the two runs is writing the document. */
export function planBusyLine(scope: PlanScope, phase: PlanLockPhase): string {
  if (phase === "for_people") return "Rewriting it for people…";
  return scope === "analysis"
    ? "Generating the AI-based analysis…"
    : "Generating the AI-based RoadMap…";
}

/** How often the runs list is read while a run is followed or listed in flight. */
export const RUNS_POLL_MS = 1500;

const SCOPES: readonly PlanScope[] = ["analysis", "roadmap"];

type RunState = Pick<GenerationRun, "purpose" | "status">;

export const inFlight = (run: Pick<GenerationRun, "status">) =>
  run.status === "queued" || run.status === "running";

function busy(runs: readonly RunState[], purpose: GenerationPurpose): boolean {
  return runs.some((run) => run.purpose === purpose && inFlight(run));
}

function byScope(test: (scope: PlanScope) => boolean): Record<PlanScope, boolean> {
  return { analysis: test("analysis"), roadmap: test("roadmap") };
}

/**
 * What the page has seen of the runs list, so a lock can outlast the moment a run ends. The server
 * marks the run for AI completed before it starts the run that writes for people, so one read of
 * the list can fall between the two and show nothing in flight.
 */
export interface LockTrack {
  /** When the runs list last answered (or failed to); 0 before it has. */
  runsAt: number;
  /** A run for AI of the scope was in flight in the last answer. */
  technical: Record<PlanScope, boolean>;
  /** A run for people of the scope was in flight in the last answer. */
  forPeople: Record<PlanScope, boolean>;
  /** When a completed run for AI of the scope was first seen ended; null when none was. */
  ended: Record<PlanScope, number | null>;
  /** When the scope's run for people was seen ending; null when none was. */
  written: Record<PlanScope, number | null>;
  /** Counts the ends the runs list revealed, whose documents nobody has asked for yet. */
  refreshes: number;
}

export const INITIAL_TRACK: LockTrack = {
  runsAt: 0,
  technical: byScope(() => false),
  forPeople: byScope(() => false),
  ended: { analysis: null, roadmap: null },
  written: { analysis: null, roadmap: null },
  refreshes: 0,
};

/**
 * A run for AI that ended at `endedAt` still holds the lock until the runs list has been read a
 * whole poll later, by when the run for people exists if the server starts one.
 */
function handingOver(endedAt: number | null, runsAt: number): endedAt is number {
  return endedAt !== null && runsAt < endedAt + RUNS_POLL_MS;
}

/** Whether the runs list must go on being read for a run that has just ended. */
export function awaitingHandover(track: LockTrack): boolean {
  return SCOPES.some((scope) => handingOver(track.ended[scope], track.runsAt));
}

/** An ended run for AI of `scope` at `at`; one already handing over keeps its earlier moment. */
function endTechnical(track: LockTrack, scope: PlanScope, at: number): LockTrack["ended"] {
  if (handingOver(track.ended[scope], track.runsAt)) return track.ended;
  return { ...track.ended, [scope]: at };
}

/** The track after the runs list answered `runs` (newest first) at `at`. */
export function trackRunsAnswer(
  track: LockTrack,
  runs: readonly RunState[],
  at: number,
): LockTrack {
  const technical = byScope((scope) => busy(runs, scope));
  const forPeople = byScope((scope) => busy(runs, FOR_PEOPLE_PURPOSE[scope]));
  let next: LockTrack = { ...track, runsAt: at, technical, forPeople };
  for (const scope of SCOPES) {
    const newest = runs.find((run) => run.purpose === scope);
    if (track.technical[scope] && !technical[scope] && newest?.status === "completed") {
      const ended = endTechnical(next, scope, at);
      if (ended !== next.ended) next = { ...next, ended, refreshes: next.refreshes + 1 };
    }
    if (track.forPeople[scope] && !forPeople[scope]) {
      next = {
        ...next,
        written: { ...next.written, [scope]: at },
        refreshes: next.refreshes + 1,
      };
    }
  }
  return next;
}

/** The track after the run this page followed ended, read at `at`. */
export function trackFollowedEnd(track: LockTrack, run: RunState, at: number): LockTrack {
  if (run.status !== "completed" || (run.purpose !== "analysis" && run.purpose !== "roadmap")) {
    return track;
  }
  const ended = endTechnical(track, run.purpose, at);
  return ended === track.ended ? track : { ...track, ended };
}

/** The Plan tab scope a run writes, or null for one outside it (QA). */
export function scopeOfPurpose(purpose: GenerationPurpose): PlanScope | null {
  if (purpose === "analysis" || purpose === "analysis_human") return "analysis";
  if (purpose === "roadmap" || purpose === "roadmap_human") return "roadmap";
  return null;
}

/** A completed run this page followed, whose draft is announced once its scope is unlocked. */
export interface PendingDraft {
  scope: PlanScope;
  /** When the run was read as completed. */
  endedAt: number;
}

/**
 * Whether the draft of a followed run is ready for review: its scope's lock has released (after the
 * handover, the run for people if one follows, and the refetch) and the documents came in after
 * the run ended. Asked of the run's own scope, whichever document is open.
 */
export function draftReady({
  pending,
  documentsAt,
  ...state
}: {
  pending: PendingDraft;
  runs: readonly RunState[];
  following: GenerationPurpose | null;
  track: LockTrack;
  documentsAt: number;
}): boolean {
  if (documentsAt <= pending.endedAt) return false;
  return planLockPhase({ tab: pending.scope, documentsAt, ...state }) === null;
}

/**
 * Whether the open document is locked, and in which phase. `following` is the purpose of the run
 * this page follows while it is in flight; `documentsAt` when the documents last answered (or
 * failed to). A run of another scope never locks this one, and Info is never locked.
 */
export function planLockPhase({
  tab,
  runs,
  following,
  track,
  documentsAt,
}: {
  tab: PlanTab;
  runs: readonly RunState[];
  following: GenerationPurpose | null;
  track: LockTrack;
  documentsAt: number;
}): PlanLockPhase | null {
  if (tab === "info") return null;
  const forPeople = FOR_PEOPLE_PURPOSE[tab];
  if (following === tab || busy(runs, tab)) return "technical";
  if (following === forPeople || busy(runs, forPeople)) return "for_people";
  // The run for AI has ended: locked until the list read a poll later and the documents after it.
  const ended = track.ended[tab];
  if (ended !== null && (handingOver(ended, track.runsAt) || documentsAt <= ended)) {
    return "technical";
  }
  // The run for people has ended: locked until the documents it wrote have come in.
  const written = track.written[tab];
  if (written !== null && documentsAt <= written) return "for_people";
  return null;
}
