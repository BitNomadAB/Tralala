import { Field, Select } from "@/components/ui/input";
import { onChoice } from "@/lib/choice";
import type { DefaultExecutionPolicy, WorkflowMode } from "@/lib/types";
import { cn } from "@/lib/utils";

const DEFAULT_POLICIES: readonly DefaultExecutionPolicy[] = ["analysis_gate", "autopilot"];

const MODES: readonly {
  value: WorkflowMode;
  label: string;
  summary: string;
}[] = [
  {
    value: "strict",
    label: "Strict",
    summary:
      "Standard governance. Every analysis, RoadMap, confirmation and QA step is approved explicitly.",
  },
  {
    value: "fasttrack",
    label: "Fasttrack",
    summary:
      "Low-friction flow. Approving the analysis publishes the RoadMap automatically, closing takes one click with optional QA, and routine assumptions stay quiet.",
  },
];

/**
 * Lets a signed-in person choose a board's governance mode (Strict vs Fasttrack) and, for
 * Fasttrack boards, the default execution policy new Loops start with.
 */
export function BoardWorkflowModeField({
  workflowMode,
  defaultExecutionPolicy,
  onChange,
  disabled = false,
  idPrefix = "board",
}: {
  workflowMode: WorkflowMode;
  defaultExecutionPolicy: DefaultExecutionPolicy;
  onChange: (next: {
    workflowMode: WorkflowMode;
    defaultExecutionPolicy: DefaultExecutionPolicy;
  }) => void;
  disabled?: boolean | undefined;
  idPrefix?: string | undefined;
}) {
  const groupName = `${idPrefix}-workflow-mode`;
  const policyId = `${idPrefix}-default-execution-policy`;

  return (
    <fieldset className="flex flex-col gap-2" disabled={disabled}>
      <legend className="text-xs font-medium text-[var(--foreground)]">Workflow mode</legend>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {MODES.map((option) => {
          const selected = workflowMode === option.value;
          return (
            <label
              key={option.value}
              className={cn(
                "flex cursor-pointer flex-col gap-1 rounded-lg border p-2.5 text-left transition-colors has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-[var(--ring)]",
                selected
                  ? "border-[var(--primary)] bg-[color-mix(in_srgb,var(--primary)_8%,transparent)]"
                  : "border-[var(--border)] bg-[var(--surface-raised)]",
                disabled && "cursor-default opacity-60",
              )}
            >
              <span className="flex items-center gap-2 text-sm font-medium text-[var(--foreground)]">
                <input
                  type="radio"
                  name={groupName}
                  value={option.value}
                  checked={selected}
                  disabled={disabled}
                  className="size-3.5 accent-[var(--primary)] focus-visible:outline-none"
                  onChange={() =>
                    onChange({
                      workflowMode: option.value,
                      defaultExecutionPolicy:
                        option.value === "strict" ? "analysis_gate" : defaultExecutionPolicy,
                    })
                  }
                />
                {option.label}
              </span>
              <span className="text-xs leading-snug text-[var(--muted-foreground)]">
                {option.summary}
              </span>
            </label>
          );
        })}
      </div>

      {workflowMode === "fasttrack" ? (
        <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-raised)] p-2.5">
          <Field
            label="Default policy for new Loops"
            htmlFor={policyId}
            hint="Can be changed per Loop. Stop rules are always respected."
          >
            <Select
              id={policyId}
              value={defaultExecutionPolicy}
              disabled={disabled}
              onChange={onChoice(DEFAULT_POLICIES, (defaultExecutionPolicy) =>
                onChange({ workflowMode, defaultExecutionPolicy }),
              )}
            >
              <option value="analysis_gate">
                Analysis gate (approve analysis, auto-publish plan)
              </option>
              <option value="autopilot">Autopilot (runs from Info through execution)</option>
            </Select>
          </Field>
        </div>
      ) : null}
    </fieldset>
  );
}
