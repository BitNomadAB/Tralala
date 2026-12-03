/** The Loop's agent choices per purpose, and which of them a save sends. */
import type { LoopAgentPreferences } from "@/lib/types";

export const PURPOSES = [
  { key: "analysis_agent_id", purpose: "analysis", label: "Analysis" },
  { key: "roadmap_agent_id", purpose: "roadmap", label: "RoadMap" },
  { key: "qa_agent_id", purpose: "qa", label: "QA instructions" },
] as const;

export type PurposeKey = (typeof PURPOSES)[number]["key"];

/** The choices a person changed in the dialog, per purpose; "" is "Board default". */
export type AgentChanges = Partial<Record<PurposeKey, string>>;

/**
 * Only the purposes whose choice differs from what is stored, "" sent as null. The server keeps
 * every purpose a request leaves out, so a choice somebody else saved meanwhile for another
 * purpose stays.
 */
export function changedChoices(
  changes: AgentChanges,
  stored: LoopAgentPreferences | undefined,
): Partial<Record<PurposeKey, string | null>> {
  const payload: Partial<Record<PurposeKey, string | null>> = {};
  for (const { key } of PURPOSES) {
    const chosen = changes[key];
    if (chosen !== undefined && chosen !== (stored?.[key] ?? "")) payload[key] = chosen || null;
  }
  return payload;
}
