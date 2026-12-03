import { Copy, PlugZap, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { usePageTitle } from "@/app/usePageTitle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { HeldButton } from "@/components/ui/held-button";
import { ReasonButton } from "@/components/ui/reason-button";
import { answered } from "@/lib/answered";
import { describeError, fieldErrors } from "@/lib/describeError";
import { fieldProblems } from "@/lib/fieldProblems";
import { presetById, presetRequirements } from "@/lib/providers";
import { useAgent, useRoleTemplates } from "@/lib/queries";
import type { Agent, AgentTestResult } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";
import { AgentConnectionFields, AgentTuningFields } from "./AgentConnectionFields";
import {
  AGENT_CONTROLS,
  answerLengthProblem,
  emptyAgentForm,
  hydrateAgentForm,
  withProvider,
  type AgentForm,
} from "./agentForm";
import { AgentIdentityFields } from "./AgentIdentityFields";
import { AgentTestResultPanel } from "./AgentTestResultPanel";
import { EditorFrame, EditorPending } from "./EditorFrame";
import { useAgentActions } from "./useAgentActions";

const DESCRIPTION =
  "The agent is its own resource: it has a stable id, its own connection and credentials, and references a shared role template. Discussions snapshot the effective prompt, so central template edits never rewrite history.";

export function AgentEditorPage() {
  const { agentId } = useParams();
  const isNew = !agentId || agentId === "new";
  const navigate = useNavigate();
  const agentQuery = useAgent(String(agentId));
  usePageTitle({ page: "agent", isNew, agent: agentQuery.data?.name });
  const rolesQuery = useRoleTemplates();
  const roles = rolesQuery.data ?? [];

  const [hydratedId, setHydratedId] = useState<string | null>(isNew ? "new" : null);
  const [form, setForm] = useState<AgentForm>(() => emptyAgentForm(isNew));
  const update = (patch: Partial<AgentForm>) => {
    setForm((current) => ({ ...current, ...patch }));
  };
  const [testResult, setTestResult] = useState<AgentTestResult | null>(null);
  // What the endpoint says it serves, filled by the connection test. Kept in state rather than on
  // the agent: it is a hint for the form, not part of the agent's configuration.
  const testModels = testResult?.models ?? [];
  const [confirming, setConfirming] = useState(false);

  // Fill the form from the loaded agent once per agent, while rendering rather than in an effect, so
  // the first paint already shows it (React: "adjusting state when a prop changes").
  const loaded: Agent | undefined = agentQuery.data;
  if (loaded && hydratedId !== loaded.id) {
    setForm((current) => hydrateAgentForm(current, loaded));
    setHydratedId(loaded.id);
  }

  const actions = useAgentActions({
    agentId,
    form,
    onTested: setTestResult,
    onDeleted: () => setConfirming(false),
  });
  // The inputs the last save was refused for, by the field the API named, with what it said about
  // each; the next save clears them.
  const saveError = actions.save.error;
  const refused = new Map(fieldErrors(saveError).map(({ field, message }) => [field, message]));
  // Once a refusal is on screen, focus goes to the first field it names, so that field is announced
  // with the message now under it. A new refusal is a new error object, so each one moves focus.
  useEffect(() => {
    const [first] = fieldProblems(saveError, AGENT_CONTROLS);
    if (first) document.getElementById(first.id)?.focus();
  }, [saveError]);

  // An agent and the role templates its form shows its role from come together, under one
  // placeholder. A new agent's role starts as none, an option that is there before the list.
  if (!isNew && !answered(agentQuery, rolesQuery)) {
    return <EditorPending what="the agent" description={DESCRIPTION} fields={6} />;
  }
  if (!isNew && agentQuery.error) {
    return (
      <p role="alert" className="text-sm text-[var(--destructive)]">
        {describeError(agentQuery.error, "Agent unavailable.")}
      </p>
    );
  }

  const stored = agentQuery.data;
  const preset = presetById(form.providerId);
  const requirements = presetRequirements(
    preset ?? {
      id: "custom",
      label: "Custom",
      baseUrl: "",
      model: "",
      baseUrlFixed: false,
      requiresApiKey: false,
      requiresModel: false,
    },
  );
  const hasStoredKey = Boolean(stored?.has_api_key);
  const endpointLocked = form.connectionType === "openai_compatible" && requirements.endpointLocked;
  const keyMissing =
    form.connectionType === "openai_compatible" &&
    requirements.apiKey === "required" &&
    !form.noKey &&
    !form.apiKey.trim() &&
    !hasStoredKey;
  const modelMissing =
    form.connectionType === "openai_compatible" &&
    requirements.model === "required" &&
    !form.model.trim();
  // A preset that documents its cap refuses a longer answer here, before the provider does.
  const lengthProblem =
    form.connectionType === "openai_compatible" ? answerLengthProblem(form, preset) : null;
  const testBlocked = actions.test.isPending
    ? "Testing…"
    : keyMissing
      ? "This provider needs a key before it can be tested."
      : !form.baseUrl.trim()
        ? "Fill in the endpoint first."
        : null;
  const canSave = Boolean(
    form.name.trim() &&
    form.baseUrl.trim() &&
    (form.roleTemplateId || form.override.trim()) &&
    !keyMissing &&
    !modelMissing &&
    !lengthProblem,
  );

  return (
    <EditorFrame
      description={DESCRIPTION}
      heading={
        <h1 className="mt-1 flex items-center gap-2 text-xl font-semibold">
          {isNew ? "New AI agent" : `Edit ${form.name || "agent"}`}
          {stored ? (
            <Badge tone={stored.enabled ? "success" : "neutral"}>
              {stored.enabled ? "enabled" : "disabled"}
            </Badge>
          ) : null}
        </h1>
      }
    >
      <form
        className="card-surface flex flex-col gap-4 p-5"
        onSubmit={(event) => {
          event.preventDefault();
          if (canSave) actions.save.mutate();
        }}
      >
        <AgentIdentityFields form={form} onChange={update} roles={roles} refused={refused} />

        <div className="grid gap-4 sm:grid-cols-2">
          <AgentConnectionFields
            form={form}
            onChange={update}
            onProviderChange={(providerId) =>
              setForm((current) => withProvider(current, providerId))
            }
            preset={preset}
            requirements={requirements}
            endpointLocked={endpointLocked}
            testModels={testModels}
            stored={stored}
            refused={refused}
          />
          <AgentTuningFields
            form={form}
            onChange={update}
            refused={refused}
            lengthProblem={lengthProblem}
          />
        </div>

        {testResult ? <AgentTestResultPanel result={testResult} /> : null}
        {stored?.last_tested_at ? (
          <p className="text-xs text-[var(--muted-foreground)]">
            Last test {stored.last_test_status} · {formatDateTime(stored.last_tested_at)}
          </p>
        ) : null}

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-[var(--border)] pt-3">
          {!isNew ? (
            <Button
              type="button"
              variant="danger"
              className="mr-auto"
              onClick={() => setConfirming(true)}
            >
              <Trash2 size={14} /> Delete
            </Button>
          ) : null}
          {/* Stays focusable while it cannot run, and says why beside it: a test under way, a
              missing key or endpoint. */}
          <ReasonButton
            type="button"
            variant="outline"
            disabledReason={testBlocked}
            onClick={() => actions.test.mutate()}
          >
            <PlugZap size={14} /> Test connection
          </ReasonButton>
          {!isNew ? (
            <HeldButton
              type="button"
              variant="outline"
              held={actions.duplicate.isPending}
              onClick={() => actions.duplicate.mutate()}
            >
              <Copy size={14} /> Duplicate
            </HeldButton>
          ) : null}
          <Button
            type="button"
            variant="ghost"
            onClick={() => {
              void navigate("/settings");
            }}
          >
            Cancel
          </Button>
          <HeldButton type="submit" held={actions.save.isPending} disabled={!canSave}>
            {actions.save.isPending ? "Saving…" : "Save agent"}
          </HeldButton>
        </div>
      </form>

      <Dialog open={confirming} onOpenChange={setConfirming}>
        <DialogContent
          title="Delete agent"
          description="Past discussions keep their role snapshots and messages."
        >
          <p className="text-sm">
            Delete <span className="font-semibold">{form.name}</span>?
          </p>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setConfirming(false)}>
              Cancel
            </Button>
            <HeldButton
              variant="danger"
              held={actions.remove.isPending}
              onClick={() => actions.remove.mutate()}
            >
              Delete agent
            </HeldButton>
          </div>
        </DialogContent>
      </Dialog>
    </EditorFrame>
  );
}
