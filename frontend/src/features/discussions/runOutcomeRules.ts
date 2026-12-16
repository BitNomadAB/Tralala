import type { DiscussionRun } from "@/lib/types";
import { by } from "./discussionRules";

/**
 * How a run ended, in plain words; null while it runs. The run's status and stop reason are
 * codes, shown only in Raw text.
 */
export function outcomeWords(run: DiscussionRun, stoppedBy: string | null = null): string | null {
  switch (run.status) {
    case "running":
      return null;
    case "paused":
      return "Paused";
    case "stopped":
      // The server stopped it before a round: nobody pressed Stop, so nobody is named.
      if (run.stop_reason === "access_ended") {
        return "The run stopped: whoever started it can no longer write in this thread";
      }
      return by("Stopped", stoppedBy);
    case "budget_exhausted":
      return "The budget ran out";
    case "no_progress":
      return "The agents repeated themselves, so the run stopped";
    case "failed":
      if (run.stop_reason === "all_participants_failed") return "No agent could be reached";
      if (run.stop_reason === "process_restart") {
        return "The run broke off when the server restarted";
      }
      return "The run broke off with an error";
    case "completed":
      return run.stop_reason === "consensus" ? "The agents agree" : "Rounds used up";
    default:
      return "The run ended";
  }
}

/**
 * The line under the sign about the latest run, or null: nothing while it runs or is paused (the
 * state says so), when the agents agree (the sign says so), or after one round asked for by a
 * reply, which simply ran.
 */
export function outcomeLine(run: DiscussionRun | null, stoppedBy: string | null): string | null {
  if (run === null || run.status === "running" || run.status === "paused") return null;
  if (run.status === "completed" && (run.stop_reason === "consensus" || !run.autonomy)) {
    return null;
  }
  return outcomeWords(run, stoppedBy);
}
