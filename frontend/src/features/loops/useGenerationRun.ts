import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useEffectEvent, useState } from "react";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import type { GenerationPurpose, GenerationRun } from "@/lib/types";
import { FOR_PEOPLE_PURPOSE, type PlanTab } from "./loopUi";
import {
  awaitingHandover,
  draftReady,
  inFlight,
  INITIAL_TRACK,
  planLockPhase,
  RUNS_POLL_MS,
  scopeOfPurpose,
  trackFollowedEnd,
  trackRunsAnswer,
  type PendingDraft,
} from "./planLock";

/** A purpose to run, or one with what the person adds to it (a RoadMap written again). */
export type GenerationAsk =
  GenerationPurpose | { purpose: GenerationPurpose; instructions: string };

/**
 * Starts a generation run for the open scope and follows it until it finishes, keeping a failed run
 * on screen until it is dismissed. `documentsAt` is when the Loop's documents last answered, so the
 * lock on the open document lasts until the text a run wrote has come in.
 */
export function useGenerationRun({
  boardId,
  loopId,
  tab,
  agentId,
  documentsAt,
  invalidate,
  onStarted,
}: {
  boardId: string;
  loopId: string;
  tab: PlanTab;
  agentId: string;
  documentsAt: number;
  invalidate: () => void;
  onStarted: () => void;
}) {
  const toast = useToast();
  // The run this page started and follows, with its purpose, which may not be the open document's.
  const [followed, setFollowed] = useState<Pick<GenerationRun, "id" | "purpose"> | null>(null);
  const runId = followed?.id ?? null;
  const [failure, setFailure] = useState<GenerationRun | null>(null);

  const generate = useMutation({
    mutationFn: (ask: GenerationAsk) => {
      const { purpose, instructions } =
        typeof ask === "string" ? { purpose: ask, instructions: "" } : ask;
      return api.startGeneration(boardId, loopId, purpose, agentId || undefined, instructions);
    },
    onSuccess: (run) => {
      setFollowed({ id: run.id, purpose: run.purpose });
      setFailure(null);
      onStarted();
      invalidate();
      toast.push({
        title: "Generation started",
        description: "Following the run…",
        variant: "success",
      });
    },
    onError: (error) => {
      toast.push({
        title: "Generation unavailable",
        description: describeError(error),
        variant: "error",
      });
    },
  });

  // Follow the run instead of asking the person to reload: generation answers in the background.
  const runQuery = useQuery({
    queryKey: ["generation-run", loopId, runId],
    queryFn: () => api.getGenerationRun(boardId, loopId, String(runId)),
    enabled: Boolean(runId),
    refetchInterval: (query) =>
      query.state.data && inFlight(query.state.data) ? RUNS_POLL_MS : false,
  });
  const run = runId ? runQuery.data : undefined;
  const runFinished = run ? ["completed", "failed", "cancelled"].includes(run.status) : false;

  // What the list showed so far, so the lock outlasts the moment between the run for AI and the
  // run for people (planLock.ts).
  const [track, setTrack] = useState(INITIAL_TRACK);

  // A failed run used to exist only as a toast that scrolled away, so "I pressed Generate and
  // nothing happened" was the honest description of a failed provider call. The last run for the
  // purpose stays on screen instead, with whatever the provider said. The Info tab reads the list
  // too: a save there asks first while any run of the Loop is in flight, including one started
  // before the dialog opened, so the list is followed for as long as it shows one, and a poll
  // longer after a run for AI ended, which shows whether a run for people follows it.
  const runsQuery = useQuery({
    queryKey: keys.generationRuns(boardId, loopId),
    queryFn: () => api.listGenerationRuns(boardId, loopId),
    refetchInterval: (query) =>
      (runId && !runFinished) || query.state.data?.some(inFlight) || awaitingHandover(track)
        ? RUNS_POLL_MS
        : false,
  });
  const runs = runsQuery.data ?? [];
  const lastRun = runs.find((entry) => entry.purpose === tab);
  // A board agent writes the brief for people of a new analysis or RoadMap in a run of its own,
  // started by the server; the list follows it, and its end brings the written view in.
  const writingForPeople =
    tab !== "info" &&
    runs.some((entry) => entry.purpose === FOR_PEOPLE_PURPOSE[tab] && inFlight(entry));
  const runsAt = Math.max(runsQuery.dataUpdatedAt, runsQuery.errorUpdatedAt);
  if (runsAt !== track.runsAt) setTrack(trackRunsAnswer(track, runs, runsAt));
  // An end the list revealed (a run this page did not follow) brings its documents in.
  const refreshEnded = useEffectEvent(() => invalidate());
  useEffect(() => {
    if (track.refreshes > 0) refreshEnded();
  }, [track.refreshes]);

  // A finished run stops being followed, and a failed one keeps its step and the provider's answer on
  // screen instead of a toast that scrolls away. Both are state, so they are set while rendering
  // (React: "adjusting state when a prop changes"); the toast and the refresh are side effects and
  // wait for the effect below.
  const [finishedRun, setFinishedRun] = useState<GenerationRun | null>(null);
  const [pendingDraft, setPendingDraft] = useState<PendingDraft | null>(null);
  const [draftsReady, setDraftsReady] = useState(0);
  const announceDraft = useEffectEvent(() => {
    toast.push({ title: "Draft ready for review", variant: "success" });
  });
  if (run && runFinished) {
    setFollowed(null);
    setTrack((current) => trackFollowedEnd(current, run, runQuery.dataUpdatedAt));
    setFinishedRun(run);
    if (run.status === "completed") {
      setFailure(null);
      const scope = scopeOfPurpose(run.purpose);
      if (scope) setPendingDraft({ scope, endedAt: runQuery.dataUpdatedAt });
    } else if (run.status === "failed") setFailure(run);
  }

  // Reads the latest toast and callbacks without re-announcing a run when they change.
  const announceFinishedRun = useEffectEvent((finished: GenerationRun) => {
    invalidate();
    if (finished.status === "completed") {
      // A planning document is ready only once its lock releases (below); QA is ready now.
      if (!scopeOfPurpose(finished.purpose)) announceDraft();
      return;
    }
    const cancelled = finished.status === "cancelled";
    toast.push({
      title: cancelled ? "Generation cancelled" : "Generation failed",
      // A cancelled run records no message, and "the provider did not answer" was not why it ended.
      description:
        finished.error_message ??
        (cancelled
          ? "The run was stopped before its result was used."
          : "The provider did not return a usable answer."),
      variant: "error",
    });
  });

  useEffect(() => {
    if (finishedRun) announceFinishedRun(finishedRun);
  }, [finishedRun]);

  const generating = Boolean(runId) && !runFinished;
  // A failed run keeps its panel until dismissed, so the step and the provider's answer stay put.
  const visibleRun = generating ? run : tab === "info" ? undefined : failure;
  const following = generating ? (followed?.purpose ?? null) : null;
  const lock = planLockPhase({ tab, runs, following, track, documentsAt });
  // "Draft ready for review" waits until the finished run's scope is unlocked, whichever document
  // is open by then, and is said once: the count goes up once per run, never with a poll.
  if (pendingDraft && draftReady({ pending: pendingDraft, runs, following, track, documentsAt })) {
    setPendingDraft(null);
    setDraftsReady((count) => count + 1);
  }
  useEffect(() => {
    if (draftsReady > 0) announceDraft();
  }, [draftsReady]);

  const cancelRun = useMutation({
    mutationFn: (id: string) => api.cancelGenerationRun(boardId, loopId, id),
    onSuccess: invalidate,
    onError: (error) => {
      toast.push({
        title: "Could not cancel the run",
        description: describeError(error),
        variant: "error",
      });
    },
  });

  return {
    generate,
    /** A run is being followed; the agent choice is locked until it finishes. */
    following: Boolean(runId),
    generating,
    visibleRun,
    /** The run of any purpose a save of Info would leave without a result, or null when none is. */
    activeRunId: generating ? runId : (runsQuery.data?.find(inFlight)?.id ?? null),
    cancelRun,
    lastRun,
    /** The runs list failed before it ever answered, so the runs are not known. */
    runsUnread: runsQuery.data === undefined && runsQuery.isError,
    /** A board agent is writing the open scope's brief for people; it is not approved meanwhile. */
    writingForPeople,
    /** Why the open document is locked until both its versions are written; null when it is not. */
    lock,
    /**
     * The runs list has answered, or failed to: before that `writingForPeople` is false because
     * nothing is known yet, not because no brief is being written. A failed list counts as answered,
     * so a person is not locked out of a decision the server still checks.
     */
    runsAnswered: !runsQuery.isPending,
    dismissFailure: () => {
      setFailure(null);
    },
  };
}
