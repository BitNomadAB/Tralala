import { Wand2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Placeholder, SkeletonLine } from "@/components/ui/placeholder";
import { useRoleTemplates } from "@/lib/queries";
import type { RoleTemplate } from "@/lib/types";
import { fieldMark, randomName, type AgentForm } from "./agentForm";

/**
 * Name, role template, description and the role prompt override. Until the role templates have
 * answered, the role field is an outline: a select whose stored role has no option yet would show
 * "No template" in its place, a default the agent does not have.
 */
export function AgentIdentityFields({
  form,
  onChange,
  roles,
  refused,
}: {
  form: AgentForm;
  onChange: (patch: Partial<AgentForm>) => void;
  roles: RoleTemplate[];
  /** The request fields the last save was refused for, with what the server said about each. */
  refused: ReadonlyMap<string, string>;
}) {
  // The same query `roles` comes from, read here for whether it has answered.
  const rolesQuery = useRoleTemplates();
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Agent name" htmlFor="agent-name" error={refused.get("name")}>
          <div className="flex gap-1.5">
            <Input
              id="agent-name"
              {...fieldMark(refused, "name")}
              value={form.name}
              onChange={(event) => onChange({ name: event.target.value })}
              required
              maxLength={200}
            />
            <Button
              type="button"
              variant="outline"
              title="Generate random name"
              aria-label="Generate random name"
              onClick={() => onChange({ name: randomName() })}
            >
              <Wand2 size={14} />
            </Button>
          </div>
        </Field>
        {rolesQuery.isPending ? (
          <Placeholder what="the role templates">
            <SkeletonLine className="h-3 w-24" />
            <SkeletonLine className="h-9" />
          </Placeholder>
        ) : (
          <Field
            label="Role template"
            htmlFor="agent-role"
            hint="Applied to future discussions only."
            error={refused.get("role_template_id")}
          >
            <Select
              id="agent-role"
              {...fieldMark(refused, "role_template_id")}
              value={form.roleTemplateId}
              onChange={(event) => onChange({ roleTemplateId: event.target.value })}
            >
              <option value="">No template (use override)</option>
              {roles.map((role) => (
                <option key={role.id} value={role.id}>
                  {role.name}
                  {role.built_in ? "" : " (custom)"}
                </option>
              ))}
            </Select>
          </Field>
        )}
      </div>

      <Field label="Description" htmlFor="agent-description" error={refused.get("description")}>
        <Textarea
          id="agent-description"
          {...fieldMark(refused, "description")}
          className="min-h-16"
          value={form.description}
          onChange={(event) => onChange({ description: event.target.value })}
          maxLength={20000}
        />
      </Field>

      <Field
        label="Role prompt override (optional)"
        htmlFor="agent-override"
        hint="Replaces the template prompt for this agent without touching the shared template."
        error={refused.get("role_prompt_override")}
      >
        <Textarea
          id="agent-override"
          {...fieldMark(refused, "role_prompt_override")}
          className="min-h-32 font-mono text-xs"
          value={form.override}
          onChange={(event) => onChange({ override: event.target.value })}
          maxLength={20000}
        />
      </Field>
    </>
  );
}
