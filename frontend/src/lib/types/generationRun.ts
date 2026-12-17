/** A generation run of a Loop: what it read, the steps it took and what it wrote. */

export interface GenerationRunRepository {
  id: string;
  name: string;
  branch: string | null;
  commit_sha: string | null;
  /** How it was read: `git_https` through the mirror (absent on GitHub entries of older runs). */
  provider?: string;
  /** When the mirror was last brought up to date. */
  fetched_at?: string;
  /** The fetch before this run failed, so the run read the mirror from `fetched_at`. */
  stale_mirror?: boolean;
  file_count: number;
  truncated: boolean;
  /** The repository's share of the run's context budget, in characters (runs since AGL-004). */
  budget_chars?: number;
  /** What its files took of that share. */
  snapshot_chars_included?: number;
  /** Not even one file fitted in the share. */
  content_omitted?: boolean;
  /** `tools` when the model read the repository itself; `file_count` is then what it could read.
   * Absent on a repository sent as a snapshot. */
  reading?: "tools";
  /** Files too large for the workspace (a run that read through tools). */
  left_out?: number;
  /** Why it could not be read, as a code (`not_found`). */
  error?: string;
  /** The same in a sentence a person reads, with what to do (runs since PLN-012). */
  problem?: string;
}

/** The stages of a run's process tree, in the order a run reaches them. */
export type RunStage = "documents" | "repository" | "writing" | "checking" | "saving";

/** What one step of the tree is: a stage's own line, a tool call, the model's note, a repair round,
 * a limit the run reached, or why something failed. */
export type RunTraceStepKind = "step" | "tool" | "note" | "repair" | "limit" | "error";

/** A step of a run's process tree that is not a tool call. */
export interface PlainTraceStep {
  stage: RunStage;
  kind: Exclude<RunTraceStepKind, "tool">;
  text: string;
  at: string;
}

/** A tool call: the tool, its arguments, and what the answer held (sizes and counts). */
export interface ToolTraceStep {
  stage: RunStage;
  kind: "tool";
  text: string;
  at: string;
  tool: string;
  arguments: Record<string, unknown>;
  answer: {
    summary?: string;
    chars?: number;
    files_read?: string[];
    lines?: [number, number] | null;
    entries?: number;
    matches?: number;
    truncated?: boolean;
    error?: string | null;
  };
}

/** One step of a run's process tree: a plain-language sentence, never a file's content. */
export type RunTraceStep = PlainTraceStep | ToolTraceStep;

/**
 * What a generation run writes; `analysis_human` and `roadmap_human` write the brief for people of
 * the analysis or the RoadMap.
 */
export type GenerationPurpose = "analysis" | "analysis_human" | "roadmap" | "roadmap_human" | "qa";

/**
 * What starting a run asks for: its purpose, the agent to run it and what a person adds to it (a
 * RoadMap written again).
 */
export interface StartGenerationInput {
  readonly purpose: GenerationPurpose;
  readonly agentId?: string;
  readonly instructions?: string;
}

export interface GenerationRun {
  id: string;
  loop_id: string;
  purpose: GenerationPurpose;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  /** The step the run reached: reading_info, analysing_repository, generating (null before 0010). */
  phase: string | null;
  error_code: string | null;
  error_message: string | null;
  attempts: number;
  output: Record<string, unknown>;
  /** Document revision ids, plus the repositories the run was based on (name, commit, file count). */
  source_revisions: Record<string, string | null | GenerationRunRepository[]>;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  model: string | null;
  agent_name: string | null;
  usage: Record<string, unknown>;
  /** The run's process tree, written step by step while it works (absent before revision 0013). */
  trace?: RunTraceStep[] | undefined;
}
