import { Select } from "@/components/ui/input";
import { onChoice } from "@/lib/choice";
import { RESULT_OPTIONS, type ResultStatus } from "./qaResults";

/** A result, or "" for none recorded yet. */
const RESULT_CHOICES: readonly (ResultStatus | "")[] = [
  "",
  ...RESULT_OPTIONS.map((option) => option.value),
];

/** The QA scenarios of the Loop's cycle, each with the result a person records for it. */
export function QaScenarioResults({
  scenarios,
  results,
  onResultChange,
  pending,
}: {
  scenarios: readonly { id: string; title: string }[];
  results: ReadonlyMap<string, ResultStatus>;
  onResultChange: (scenarioId: string, status: ResultStatus | "") => void;
  pending: boolean;
}) {
  if (scenarios.length === 0) {
    return null;
  }
  return (
    <ul className="flex flex-col gap-1.5">
      {scenarios.map((scenario) => (
        <li
          key={scenario.id}
          className="flex flex-wrap items-center gap-2 rounded-md border border-[var(--border)] px-2 py-1.5"
        >
          <span className="font-mono text-xs text-[var(--muted-foreground)]">{scenario.id}</span>
          <span className="text-sm">{scenario.title}</span>
          <Select
            className="ml-auto h-7 w-auto"
            aria-label={`Result for ${scenario.id}`}
            disabled={pending}
            value={results.get(scenario.id) ?? ""}
            onChange={onChoice(RESULT_CHOICES, (result) => onResultChange(scenario.id, result))}
          >
            <option value="">Not recorded</option>
            {RESULT_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </Select>
        </li>
      ))}
    </ul>
  );
}
