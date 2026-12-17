import { Field, Select } from "@/components/ui/input";
import { onChoice } from "@/lib/choice";
import type { ExecutionPolicy } from "@/lib/types";

const POLICIES: readonly ExecutionPolicy[] = ["analysis_gate", "autopilot", "gated"];

/**
 * Lets a signed-in person choose how planning transitions behave for a Loop on a Fasttrack board.
 * Strict boards always enforce the classic gated workflow and do not show this field.
 */
export function LoopExecutionPolicyField({
  id,
  value,
  onChange,
  disabled = false,
}: {
  id: string;
  value: ExecutionPolicy;
  onChange: (policy: ExecutionPolicy) => void;
  disabled?: boolean | undefined;
}) {
  return (
    <Field
      label="Execution policy"
      htmlFor={id}
      hint="Controls how planning transitions run on this Fasttrack board. Stop rules are always respected."
    >
      <Select id={id} value={value} disabled={disabled} onChange={onChoice(POLICIES, onChange)}>
        <option value="analysis_gate">
          Analysis gate (approve analysis, auto-publish RoadMap)
        </option>
        <option value="autopilot">Autopilot (runs from Info through execution)</option>
        <option value="gated">Strict (approve analysis and RoadMap separately)</option>
      </Select>
    </Field>
  );
}
