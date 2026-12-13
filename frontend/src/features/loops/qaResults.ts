import type { QaCycle } from "@/lib/types";

export type ResultStatus = "passed" | "failed" | "blocked" | "not_run" | "not_applicable";

export const RESULT_OPTIONS: { value: ResultStatus; label: string }[] = [
  { value: "passed", label: "Passed" },
  { value: "failed", label: "Failed" },
  { value: "blocked", label: "Blocked" },
  { value: "not_run", label: "Not run" },
  { value: "not_applicable", label: "Not applicable" },
];

/** Results are chronological. A later result replaces an earlier attempt for the same test. */
export function recordedResults(cycle: QaCycle) {
  const saved = new Map<string, ResultStatus>();
  for (const result of cycle.results) {
    const option = RESULT_OPTIONS.find((item) => item.value === result.status);
    if (option && result.instruction_revision === cycle.instruction_revision) {
      saved.set(result.scenario_id, option.value);
    }
  }
  return saved;
}
