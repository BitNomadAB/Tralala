import { records } from "@/lib/json";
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

/** A scenario of the cycle's instructions for people, which a person records a result for. */
export interface QaScenario {
  id: string;
  title: string;
}

/** The cycle's scenarios, read from its instructions; an entry without an id and a title is left out. */
export function qaScenarios(cycle: Pick<QaCycle, "human_instructions">): QaScenario[] {
  return records(cycle.human_instructions.scenarios).flatMap(({ id, title }) =>
    typeof id === "string" && typeof title === "string" ? [{ id, title }] : [],
  );
}
