import { Field, Input, Select } from "@/components/ui/input";
import { onChoice } from "@/lib/choice";
import { PROVIDER_PRESETS, type PresetRequirements, type ProviderPreset } from "@/lib/providers";
import type { Agent, ConnectionType } from "@/lib/types";
import { fieldMark, MAX_TIMEOUT_SECONDS, type AgentForm } from "./agentForm";

const CONNECTION_TYPES: readonly ConnectionType[] = ["openai_compatible", "a2a"];

/** How Tralala reaches the agent: transport, provider preset, endpoint, model and credential. */
export function AgentConnectionFields({
  form,
  onChange,
  onProviderChange,
  preset,
  requirements,
  endpointLocked,
  testModels,
  stored,
  refused,
}: {
  form: AgentForm;
  onChange: (patch: Partial<AgentForm>) => void;
  onProviderChange: (providerId: string) => void;
  preset: ProviderPreset | undefined;
  requirements: PresetRequirements;
  endpointLocked: boolean;
  testModels: string[];
  stored: Agent | undefined;
  /** The request fields the last save was refused for, with what the server said about each. */
  refused: ReadonlyMap<string, string>;
}) {
  const { connectionType, noKey } = form;
  const hasStoredKey = Boolean(stored?.has_api_key);
  return (
    <>
      <Field
        label="Connection type"
        htmlFor="agent-connection"
        error={refused.get("connection_type")}
        hint={
          connectionType === "a2a"
            ? "An agent that already runs outside Tralala. It brings its own tools, memory and way of working; the role here only decides how it answers in this board."
            : "A model endpoint you point Tralala at. It has no tools or memory of its own here: Tralala sends the role prompt and the conversation, and the model answers as that role."
        }
      >
        <Select
          id="agent-connection"
          {...fieldMark(refused, "connection_type")}
          value={connectionType}
          onChange={onChoice(CONNECTION_TYPES, (connectionType) => onChange({ connectionType }))}
        >
          <option value="openai_compatible">OpenAI-compatible API — a model you point at</option>
          <option value="a2a">A2A agent — an agent that already exists</option>
        </Select>
      </Field>
      {connectionType === "openai_compatible" ? (
        <Field
          label="Provider preset"
          htmlFor="agent-provider"
          hint={preset?.hint ?? "Prefills the base URL and default model."}
        >
          <Select
            id="agent-provider"
            value={form.providerId}
            onChange={(event) => onProviderChange(event.target.value)}
          >
            {PROVIDER_PRESETS.map((entry) => (
              <option key={entry.id} value={entry.id}>
                {entry.label}
              </option>
            ))}
          </Select>
        </Field>
      ) : null}
      <Field
        label={connectionType === "a2a" ? "Agent endpoint or card URL" : "API base URL"}
        htmlFor="agent-base-url"
        error={refused.get("base_url")}
        hint={
          endpointLocked
            ? "Fixed by the preset. Choose Custom to point somewhere else."
            : "Credentials are encrypted; local endpoints are allowed."
        }
      >
        <Input
          id="agent-base-url"
          {...fieldMark(refused, "base_url")}
          value={form.baseUrl}
          onChange={(event) => onChange({ baseUrl: event.target.value })}
          placeholder={
            connectionType === "a2a"
              ? "http://host.docker.internal:9001"
              : "http://host.docker.internal:<port>/v1"
          }
          readOnly={endpointLocked}
          required
        />
        {preset?.docsUrl ? (
          <a
            className="text-xs underline text-[var(--muted-foreground)]"
            href={preset.docsUrl}
            target="_blank"
            rel="noreferrer noopener"
          >
            {preset.label} API documentation
          </a>
        ) : null}
      </Field>
      <Field
        label={
          connectionType === "a2a"
            ? "Model identifier"
            : requirements.model === "required"
              ? "Model identifier (required)"
              : "Model identifier (optional)"
        }
        htmlFor="agent-model"
        error={refused.get("model")}
        hint={
          connectionType === "a2a"
            ? "Optional. The A2A agent chooses its own model."
            : testModels.length > 0
              ? `${testModels.length} model(s) reported by the endpoint — pick one, or type a name it accepts.`
              : (preset?.hint ?? "Run the connection test to see which models the endpoint offers.")
        }
      >
        <Input
          id="agent-model"
          {...fieldMark(refused, "model")}
          value={form.model}
          onChange={(event) => onChange({ model: event.target.value })}
          placeholder={
            connectionType === "a2a" ? "" : (preset?.modelPlaceholder ?? "llama-3.1-8b-instruct")
          }
          list={testModels.length > 0 ? "agent-model-options" : undefined}
        />
        {testModels.length > 0 ? (
          <datalist id="agent-model-options">
            {testModels.map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
        ) : null}
      </Field>
      <Field
        label={
          noKey
            ? "API key (not used)"
            : hasStoredKey
              ? "Replace API key"
              : requirements.apiKey === "required" && connectionType !== "a2a"
                ? "API key (required)"
                : "API key (optional)"
        }
        htmlFor="agent-api-key"
        error={refused.get("api_key")}
        hint={
          hasStoredKey
            ? `A key is stored${stored?.api_key_hint ? ` (${stored.api_key_hint})` : ""}. Leave empty to keep it.`
            : connectionType === "a2a"
              ? "Only if the agent card requires one."
              : requirements.apiKey === "required"
                ? "This provider rejects calls without a key."
                : "Not used by this provider; a local endpoint accepts calls without one."
        }
      >
        <Input
          id="agent-api-key"
          {...fieldMark(refused, "api_key")}
          type="password"
          autoComplete="off"
          value={noKey ? "" : form.apiKey}
          disabled={noKey}
          onChange={(event) => onChange({ apiKey: event.target.value })}
          placeholder={noKey ? "not used" : stored?.has_api_key ? "••••" : ""}
        />
        <label className="mt-1 flex items-center gap-2 text-xs">
          <input
            type="checkbox"
            checked={noKey}
            onChange={(event) =>
              onChange(event.target.checked ? { noKey: true, apiKey: "" } : { noKey: false })
            }
          />
          This endpoint needs no key
        </label>
        {noKey ? (
          <p className="text-xs text-[var(--muted-foreground)]">
            No <code>Authorization</code> header is sent, in the test or in a call. A model on the
            same machine or network usually works this way.
          </p>
        ) : null}
      </Field>
    </>
  );
}

/** Sampling, limits and whether discussions may use the agent. */
export function AgentTuningFields({
  form,
  onChange,
  refused,
  lengthProblem,
}: {
  form: AgentForm;
  onChange: (patch: Partial<AgentForm>) => void;
  /** The request fields the last save was refused for, with what the server said about each. */
  refused: ReadonlyMap<string, string>;
  /** Why the answer length is above the preset's cap, or null. */
  lengthProblem: string | null;
}) {
  return (
    <>
      <Field
        label="Temperature"
        htmlFor="agent-temperature"
        error={refused.get("temperature")}
        hint="Empty uses the provider's default."
      >
        <Input
          id="agent-temperature"
          {...fieldMark(refused, "temperature")}
          type="number"
          step="0.1"
          min={0}
          max={2}
          placeholder="provider default"
          value={form.temperature}
          onChange={(event) => onChange({ temperature: event.target.value })}
        />
      </Field>
      <Field
        label="Maximum answer length (tokens)"
        htmlFor="agent-max-tokens"
        hint="Empty uses the provider's default."
        error={refused.get("max_output_tokens") ?? lengthProblem}
      >
        <Input
          id="agent-max-tokens"
          {...fieldMark(refused, "max_output_tokens")}
          type="number"
          min={1}
          placeholder="provider default"
          value={form.maxTokens}
          onChange={(event) => onChange({ maxTokens: event.target.value })}
        />
      </Field>
      <Field
        label="Timeout (seconds)"
        htmlFor="agent-timeout"
        error={refused.get("timeout_seconds")}
        hint="How long a call waits for the answer; a connection test waits at most 30 s."
      >
        <Input
          id="agent-timeout"
          {...fieldMark(refused, "timeout_seconds")}
          type="number"
          min={1}
          max={MAX_TIMEOUT_SECONDS}
          value={form.timeoutSeconds}
          onChange={(event) => onChange({ timeoutSeconds: event.target.value })}
        />
      </Field>
      <label className="mt-6 flex items-center gap-2 text-sm">
        <input
          id="agent-enabled"
          type="checkbox"
          {...fieldMark(refused, "enabled")}
          checked={form.enabled}
          onChange={(event) => onChange({ enabled: event.target.checked })}
        />
        Enabled for discussions
      </label>
    </>
  );
}
