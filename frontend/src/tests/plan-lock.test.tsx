import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  awaitingHandover,
  draftReady,
  INITIAL_TRACK,
  planBusyLine,
  planLockPhase,
  RUNS_POLL_MS,
  scopeOfPurpose,
  trackFollowedEnd,
  trackRunsAnswer,
  type LockTrack,
} from "@/features/loops/planLock";
import type { GenerationRun } from "@/lib/types";
import { apiPath, ok } from "./msw/envelope";
import { generationRun, LOOP_ID, LOOP_PATH, planningDialogHandlers } from "./msw/loops";
import { server } from "./msw/server";
import { briefDocuments, openBrief, ROADMAP_GOAL } from "./renderBrief";
import { renderDocuments } from "./renderDocuments";

const run = (purpose: GenerationRun["purpose"], status: GenerationRun["status"]) =>
  generationRun(status, null, { id: `${purpose}-${status}`, purpose });

const lockOf = (runs: GenerationRun[], extra: Partial<Parameters<typeof planLockPhase>[0]> = {}) =>
  planLockPhase({
    tab: "analysis",
    runs,
    following: null,
    track: INITIAL_TRACK,
    documentsAt: 1,
    ...extra,
  });

/** The documents with both briefs on the analysis, with a runs list that `list` answers each time. */
function openWithList(list: () => GenerationRun[]) {
  const { handlers } = planningDialogHandlers();
  server.use(
    http.get(apiPath(`${LOOP_PATH}/documents`), () =>
      ok({ loop_id: LOOP_ID, loop_version: 1, documents: briefDocuments(), approvals: {} }),
    ),
    http.get(apiPath(`${LOOP_PATH}/generation-runs`), () => ok(list())),
    ...handlers,
  );
  renderDocuments("analysis");
}

/**
 * Fake time that also moves on its own, so the page loads as usual; `aPollLater` then jumps one
 * poll of the runs list instead of waiting for it. The user-event clicks move the same clock.
 */
function pollingClock() {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  return userEvent.setup({
    advanceTimers: (delay) => {
      vi.advanceTimersByTime(delay);
    },
  });
}

async function aPollLater() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(RUNS_POLL_MS);
  });
}

afterEach(() => {
  vi.useRealTimers();
});

const ANALYSIS_LINE = "Generating the AI-based analysis…";
const ROADMAP_LINE = "Generating the AI-based RoadMap…";
const FOR_PEOPLE_LINE = "Rewriting it for people…";

describe("the lock on a planning document", () => {
  it("names the phase in the words the page shows", () => {
    expect(planBusyLine("analysis", "technical")).toBe(ANALYSIS_LINE);
    expect(planBusyLine("roadmap", "technical")).toBe(ROADMAP_LINE);
    expect(planBusyLine("roadmap", "for_people")).toBe(FOR_PEOPLE_LINE);
  });

  it("locks a scope while its run for AI or for people is in flight, and nothing else", () => {
    expect(lockOf([run("analysis", "running")])).toBe("technical");
    expect(lockOf([run("analysis", "queued")])).toBe("technical");
    expect(lockOf([run("analysis_human", "running")])).toBe("for_people");
    // The run for AI comes first: a new text is on its way.
    expect(lockOf([run("analysis_human", "running"), run("analysis", "running")])).toBe(
      "technical",
    );
    expect(lockOf([run("roadmap", "running"), run("roadmap_human", "running")])).toBeNull();
    expect(lockOf([run("analysis", "running")], { tab: "info" })).toBeNull();
    for (const status of ["completed", "failed", "cancelled"] as const) {
      expect(lockOf([run("analysis_human", status), run("analysis", "completed")])).toBeNull();
    }
  });

  it("locks by the followed run's own purpose, whichever document is open", () => {
    expect(lockOf([], { following: "analysis" })).toBe("technical");
    expect(lockOf([], { following: "analysis_human" })).toBe("for_people");
    expect(lockOf([], { following: "analysis", tab: "roadmap" })).toBeNull();
    expect(lockOf([], { following: "roadmap", tab: "roadmap" })).toBe("technical");
  });

  it("holds a completed run for AI until the list was read a poll later and the documents after", () => {
    const running = trackRunsAnswer(INITIAL_TRACK, [run("analysis", "running")], 1000);
    // The read that falls between the two runs: nothing in flight.
    const ended = trackRunsAnswer(running, [run("analysis", "completed")], 2000);
    expect(ended.ended.analysis).toBe(2000);
    expect(ended.refreshes).toBe(1);
    expect(awaitingHandover(ended)).toBe(true);
    expect(lockOf([run("analysis", "completed")], { track: ended, documentsAt: 2100 })).toBe(
      "technical",
    );
    // A poll later the list still shows no run for people: there is none, and the lock goes once
    // the documents have come in after the end.
    const later = trackRunsAnswer(ended, [run("analysis", "completed")], 2000 + RUNS_POLL_MS);
    expect(awaitingHandover(later)).toBe(false);
    expect(lockOf([run("analysis", "completed")], { track: later, documentsAt: 1900 })).toBe(
      "technical",
    );
    expect(lockOf([run("analysis", "completed")], { track: later, documentsAt: 2100 })).toBeNull();
    // The RoadMap tab was never held.
    expect(lockOf([], { tab: "roadmap", track: ended, documentsAt: 2100 })).toBeNull();
  });

  it("holds no failed or cancelled run for AI", () => {
    const running = trackRunsAnswer(INITIAL_TRACK, [run("analysis", "running")], 1000);
    for (const status of ["failed", "cancelled"] as const) {
      const ended = trackRunsAnswer(running, [run("analysis", status)], 2000);
      expect(ended.ended.analysis).toBeNull();
      expect(lockOf([run("analysis", status)], { track: ended, documentsAt: 2100 })).toBeNull();
      expect(trackFollowedEnd(running, run("analysis", status), 2000)).toBe(running);
    }
  });

  it("takes the end of a followed run once, keeping an earlier end still handing over", () => {
    const followed = trackFollowedEnd(INITIAL_TRACK, run("roadmap", "completed"), 5000);
    expect(followed.ended.roadmap).toBe(5000);
    // The list revealing the same end a moment later keeps the first moment.
    const listed = trackRunsAnswer(
      { ...followed, technical: { analysis: false, roadmap: true } },
      [run("roadmap", "completed")],
      5100,
    );
    expect(listed.ended.roadmap).toBe(5000);
    expect(listed.refreshes).toBe(0);
    expect(trackFollowedEnd(followed, run("roadmap_human", "completed"), 6000)).toBe(followed);
  });

  it("holds the run for people until the documents it wrote have come in", () => {
    const writing = trackRunsAnswer(INITIAL_TRACK, [run("analysis_human", "running")], 1000);
    const written: LockTrack = trackRunsAnswer(writing, [run("analysis_human", "failed")], 2000);
    expect(written.written.analysis).toBe(2000);
    expect(written.refreshes).toBe(1);
    const runs = [run("analysis_human", "failed")];
    expect(lockOf(runs, { track: written, documentsAt: 1500 })).toBe("for_people");
    expect(lockOf(runs, { track: written, documentsAt: 2500 })).toBeNull();
  });

  it("holds a followed run's draft until its own scope is unlocked and the documents came in", () => {
    expect(scopeOfPurpose("roadmap_human")).toBe("roadmap");
    expect(scopeOfPurpose("qa")).toBeNull();
    const pending = { scope: "analysis", endedAt: 2000 } as const;
    const ended = trackFollowedEnd(INITIAL_TRACK, run("analysis", "completed"), 2000);
    const later = trackRunsAnswer(ended, [], 2000 + RUNS_POLL_MS);
    const ready = (runs: GenerationRun[], track: LockTrack, documentsAt: number) =>
      draftReady({ pending, runs, following: null, track, documentsAt });
    expect(ready([], ended, 2100)).toBe(false);
    expect(ready([], later, 2000)).toBe(false);
    expect(ready([run("analysis_human", "running")], later, 4000)).toBe(false);
    expect(ready([], later, 4000)).toBe(true);
    // Its own scope, not the open one: a RoadMap run does not hold an analysis draft.
    expect(ready([run("roadmap", "running")], later, 4000)).toBe(true);
  });
});

describe("the locked document", () => {
  it("stands in for the analysis while its run for AI works", async () => {
    openBrief(briefDocuments(), "analysis", [run("analysis", "running")]);
    expect(await screen.findByText(ANALYSIS_LINE)).toBeInTheDocument();
    expect(
      screen.getByText("The analysis shows here when it is ready to review."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Yes, with conditions")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve analysis" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reset analysis" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Feedback (optional)")).not.toBeInTheDocument();
    // The For AI view is locked as well.
    await userEvent.setup().click(screen.getByRole("button", { name: "For AI" }));
    expect(screen.getByText(ANALYSIS_LINE)).toBeInTheDocument();
    expect(screen.queryByText("Analysis (AI)")).not.toBeInTheDocument();
  });

  it("stands in for the analysis while it is rewritten for people", async () => {
    openBrief(briefDocuments(), "analysis", [
      run("analysis_human", "running"),
      run("analysis", "completed"),
    ]);
    expect(await screen.findByText(FOR_PEOPLE_LINE)).toBeInTheDocument();
    expect(screen.queryByText("Yes, with conditions")).not.toBeInTheDocument();
    expect(screen.queryByText("Analysis (AI)")).not.toBeInTheDocument();
  });

  it("shows the brief once both runs are done", async () => {
    openBrief(briefDocuments(), "analysis", [
      run("analysis_human", "completed"),
      run("analysis", "completed"),
    ]);
    expect(await screen.findByText("Yes, with conditions")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /^Approve analysis/ })).toBeEnabled();
    expect(screen.queryByText(FOR_PEOPLE_LINE)).not.toBeInTheDocument();
    expect(screen.queryByText(ANALYSIS_LINE)).not.toBeInTheDocument();
  });

  it("shows the view rendered from the structure when the run for people failed", async () => {
    openBrief(
      briefDocuments({
        current_payload: null,
        current_content: "People confirm by e-mail.",
        current_provenance: { rendered: true },
      }),
      "analysis",
      [run("analysis_human", "failed"), run("analysis", "completed")],
    );
    expect(await screen.findByText("Rendered from the structure")).toBeInTheDocument();
    expect(screen.queryByText(FOR_PEOPLE_LINE)).not.toBeInTheDocument();
  });

  it.each([
    ["roadmap", ROADMAP_LINE],
    ["roadmap_human", FOR_PEOPLE_LINE],
  ] as const)("locks the RoadMap while a %s run works", async (purpose, line) => {
    openBrief(briefDocuments(), "roadmap", [run(purpose, "running")]);
    expect(await screen.findByText(line)).toBeInTheDocument();
    expect(
      screen.getByText("The RoadMap shows here when it is ready to review."),
    ).toBeInTheDocument();
    expect(screen.queryByText(ROADMAP_GOAL)).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /^Phase / })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Approve RoadMap/ })).not.toBeInTheDocument();
  });

  it("leaves the other scope and Info open while a run works", async () => {
    openBrief(briefDocuments(), "roadmap", [run("analysis", "running")]);
    expect(await screen.findByText(ROADMAP_GOAL)).toBeInTheDocument();
    expect(screen.queryByText(ANALYSIS_LINE)).not.toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Analysis" }));
    expect(await screen.findByText(ANALYSIS_LINE)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Info" }));
    expect(await screen.findByLabelText("Write or revise Info")).toBeInTheDocument();
    expect(screen.queryByText(ANALYSIS_LINE)).not.toBeInTheDocument();
  });

  it("locks the scope of the run this page started, by the run's own purpose", async () => {
    openBrief(briefDocuments(), "analysis");
    server.use(
      http.post(apiPath(`${LOOP_PATH}/generation-runs`), () =>
        ok(generationRun("queued", null, { purpose: "analysis" })),
      ),
      http.get(apiPath(`${LOOP_PATH}/generation-runs/run-1`), () =>
        ok(generationRun("running", "generating", { purpose: "analysis" })),
      ),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Generate analysis/ }));
    // The runs list never shows it here; the followed run locks by itself.
    expect(await screen.findByText(ANALYSIS_LINE)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "RoadMap" }));
    expect(await screen.findByText(ROADMAP_GOAL)).toBeInTheDocument();
    expect(screen.queryByText(ANALYSIS_LINE)).not.toBeInTheDocument();
  });

  it("stays locked through a read of the list that falls between the two runs", async () => {
    pollingClock();
    let reads = 0;
    openWithList(() => {
      reads += 1;
      // First the run for AI; then two reads with nothing in flight (the one that reveals the end
      // and the refresh it asks for); then the run for people the server started.
      if (reads === 1) return [run("analysis", "running")];
      if (reads <= 3) return [run("analysis", "completed")];
      return [run("analysis_human", "running"), run("analysis", "completed")];
    });
    expect(await screen.findByText(ANALYSIS_LINE)).toBeInTheDocument();
    await aPollLater();
    await waitFor(() => expect(reads).toBeGreaterThanOrEqual(3));
    expect(screen.getByText(ANALYSIS_LINE)).toBeInTheDocument();
    expect(screen.queryByText("Yes, with conditions")).not.toBeInTheDocument();
    // The list is read again a poll later, and the run for people takes the lock over.
    await aPollLater();
    expect(await screen.findByText(FOR_PEOPLE_LINE)).toBeInTheDocument();
    expect(screen.queryByText("Yes, with conditions")).not.toBeInTheDocument();
  });

  it("says the draft is ready once, when the brief for people is in, not when the run ends", async () => {
    const user = pollingClock();
    let stage: "writing" | "rewriting" | "done" = "writing";
    let runReads = 0;
    openWithList(() => {
      if (stage === "writing") return [run("analysis", "running")];
      const human = run("analysis_human", stage === "rewriting" ? "running" : "completed");
      return [human, run("analysis", "completed")];
    });
    server.use(
      http.post(apiPath(`${LOOP_PATH}/generation-runs`), () =>
        ok(generationRun("queued", null, { purpose: "analysis" })),
      ),
      http.get(apiPath(`${LOOP_PATH}/generation-runs/run-1`), () => {
        runReads += 1;
        const status = stage === "writing" ? "running" : "completed";
        return ok(generationRun(status, null, { purpose: "analysis" }));
      }),
    );
    await user.click(await screen.findByRole("button", { name: /Generate analysis/ }));
    expect(await screen.findByText(ANALYSIS_LINE)).toBeInTheDocument();
    // The line shows as soon as the run is started; the run for AI has been read as running once
    // before it ends, or the first read would already find it ended.
    await waitFor(() => expect(runReads).toBe(1));
    stage = "rewriting";
    // The run for AI has ended and the run for people writes: nothing to review yet.
    await aPollLater();
    expect(await screen.findByText(FOR_PEOPLE_LINE)).toBeInTheDocument();
    await waitFor(() => expect(runReads).toBeGreaterThanOrEqual(2));
    expect(screen.queryByText("Draft ready for review")).not.toBeInTheDocument();
    // The person opens the RoadMap meanwhile; the analysis's draft is still announced, once.
    await user.click(screen.getByRole("button", { name: "RoadMap" }));
    stage = "done";
    await aPollLater();
    expect(await screen.findByText("Draft ready for review")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Analysis" }));
    expect(await screen.findByText("Yes, with conditions")).toBeInTheDocument();
    expect(screen.getAllByText("Draft ready for review")).toHaveLength(1);
  });
});
