export interface ProviderPreset {
  id: string;
  label: string;
  /** The endpoint this provider serves. Empty means "fill it in yourself". */
  baseUrl: string;
  model: string;
  hint?: string;
  /** A hosted provider has one endpoint; a local one runs wherever you installed it. */
  baseUrlFixed: boolean;
  /** Whether a call is expected to carry a credential. */
  requiresApiKey: boolean;
  /** Whether the endpoint needs a model name at all. */
  requiresModel: boolean;
  modelPlaceholder?: string;
  docsUrl?: string;
  /** The longest answer the provider documents, in tokens; set only where it documents one. */
  maxOutputTokens?: number;
}

/**
 * Tralala calls a model from its backend container, where 127.0.0.1 is the container itself, so a
 * local preset points at the host by the name Docker gives it. The backend adds the same sentence
 * to a failed connection test (`CONTAINER_HINT` in `backend/app/services/connections.py`), and a
 * backend unit test holds the two equal.
 */
export const CONTAINER_HINT =
  "From the Tralala container, 127.0.0.1 is the container itself. Use host.docker.internal for a model on the same machine, or the machine's LAN address for another one. If the test still cannot connect, open the model server one step at a time: on Linux let it listen on the Docker bridge address (usually 172.17.0.1), and only if nothing narrower works on all interfaces (0.0.0.0), which opens the model to every network the machine is on.";

/**
 * Known OpenAI-compatible providers. A preset prefills the endpoint and says what the provider
 * actually needs, so the form stops asking for a key a local server does not use and stops letting a
 * hosted provider be saved without one. It never restricts what an agent may use: anything else is
 * configured as "Custom".
 */
export const PROVIDER_PRESETS: ProviderPreset[] = [
  {
    id: "custom",
    label: "Custom / self-hosted (OpenAI-compatible)",
    baseUrl: "",
    model: "",
    hint: `Point at any OpenAI-compatible server or gateway. Nothing is assumed about the key. ${CONTAINER_HINT}`,
    baseUrlFixed: false,
    requiresApiKey: false,
    requiresModel: false,
    modelPlaceholder: "the name the endpoint reports",
  },
  {
    id: "deepseek",
    label: "DeepSeek",
    baseUrl: "https://api.deepseek.com/v1",
    model: "deepseek-flash",
    hint: "deepseek-flash (fast) or deepseek-v4-pro (deep reasoning), as reported by /models.",
    baseUrlFixed: true,
    requiresApiKey: true,
    requiresModel: true,
    modelPlaceholder: "deepseek-flash",
    docsUrl: "https://api-docs.deepseek.com",
  },
  {
    id: "openai",
    label: "OpenAI",
    baseUrl: "https://api.openai.com/v1",
    model: "gpt-4o-mini",
    hint: "A project key is required and the endpoint is fixed.",
    baseUrlFixed: true,
    requiresApiKey: true,
    requiresModel: true,
    modelPlaceholder: "gpt-4o-mini",
    docsUrl: "https://platform.openai.com/docs/api-reference",
  },
  {
    id: "openrouter",
    label: "OpenRouter",
    baseUrl: "https://openrouter.ai/api/v1",
    model: "",
    hint: "Model ids are vendor-prefixed, for example anthropic/claude-sonnet-4.",
    baseUrlFixed: true,
    requiresApiKey: true,
    requiresModel: true,
    modelPlaceholder: "anthropic/claude-sonnet-4",
    docsUrl: "https://openrouter.ai/docs",
  },
  {
    id: "ollama",
    label: "Ollama (local)",
    baseUrl: "http://host.docker.internal:11434/v1",
    model: "llama3.1",
    hint: `Ollama ignores the key. ${CONTAINER_HINT}`,
    baseUrlFixed: false,
    requiresApiKey: false,
    requiresModel: true,
    modelPlaceholder: "llama3.1",
    docsUrl: "https://github.com/ollama/ollama/blob/main/docs/openai.md",
  },
  {
    id: "llamacpp",
    label: "llama.cpp (local)",
    baseUrl: "http://host.docker.internal:8081/v1",
    model: "",
    hint: `Start llama-server with --port 8081: its own default, 8080, is the port Tralala uses. The server usually serves one model and ignores the name; no key is needed unless you put one in front. ${CONTAINER_HINT}`,
    baseUrlFixed: false,
    requiresApiKey: false,
    requiresModel: false,
    modelPlaceholder: "usually ignored",
    docsUrl: "https://github.com/ggml-org/llama.cpp/tree/master/tools/server",
  },
  {
    id: "vllm",
    label: "vLLM (local)",
    baseUrl: "http://host.docker.internal:8000/v1",
    model: "",
    hint: `vLLM serves on port 8000 and expects the model name it was started with; no key is needed unless it was started with --api-key. ${CONTAINER_HINT}`,
    baseUrlFixed: false,
    requiresApiKey: false,
    requiresModel: true,
    modelPlaceholder: "the model vllm serve was started with",
    docsUrl: "https://docs.vllm.ai/",
  },
  {
    id: "lmstudio",
    label: "LM Studio (local)",
    baseUrl: "http://host.docker.internal:1234/v1",
    model: "",
    hint: `Start the server on LM Studio's Developer page; it serves on port 1234 and needs no key. ${CONTAINER_HINT}`,
    baseUrlFixed: false,
    requiresApiKey: false,
    requiresModel: true,
    modelPlaceholder: "the model id LM Studio shows",
    docsUrl: "https://lmstudio.ai/docs",
  },
];

export function presetById(id: string): ProviderPreset | undefined {
  return PROVIDER_PRESETS.find((preset) => preset.id === id);
}

export function providerLabelFor(baseUrl: string): string | undefined {
  const match = PROVIDER_PRESETS.find(
    (preset) => preset.baseUrl && baseUrl.startsWith(preset.baseUrl),
  );
  return match?.label;
}

/** What the form must show for one preset: which fields it needs and which it locks. */
export interface PresetRequirements {
  apiKey: "required" | "not-needed";
  model: "required" | "optional";
  endpointLocked: boolean;
}

export function presetRequirements(preset: ProviderPreset): PresetRequirements {
  return {
    apiKey: preset.requiresApiKey ? "required" : "not-needed",
    model: preset.requiresModel ? "required" : "optional",
    endpointLocked: preset.baseUrlFixed,
  };
}
