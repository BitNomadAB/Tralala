import { Bot, GitBranch } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { QuietPlaceholder, SkeletonLine } from "@/components/ui/placeholder";
import { answered, type Answerable } from "@/lib/answered";
import { describeError } from "@/lib/describeError";

/** A list the board's context names its entries from, as its query answers it. */
interface Named extends Answerable {
  data?: readonly { id: string; name: string }[] | undefined;
  error: Error | null;
}

/** The names of `ids` in `named`'s answer, in the order of `ids`; unknown ids are left out. */
function names(ids: readonly string[], named: Named): string[] {
  const entries = named.data ?? [];
  return ids
    .map((id) => entries.find((entry) => entry.id === id)?.name)
    .filter((name): name is string => Boolean(name));
}

/**
 * What this board is about: the code it may read and the agents that may work on it. Until both
 * lists have answered a quiet line stands in for the names, since "none selected" or "any enabled
 * agent" would be a guess; it sits in an expander under the page, whose own placeholder has said
 * what loads. A list that could not be read says so.
 */
export function BoardContext({
  agentIds,
  repositoryIds,
  agents,
  repositories,
}: {
  agentIds: string[];
  repositoryIds: string[];
  agents: Named;
  repositories: Named;
}) {
  if (!answered(agents, repositories)) {
    return (
      <QuietPlaceholder className="mt-1.5">
        <SkeletonLine className="w-80 max-w-full" />
      </QuietPlaceholder>
    );
  }
  const failed = repositories.error ?? agents.error;
  if (failed) {
    return (
      <p role="alert" className="mt-1.5 text-xs text-[var(--destructive)]">
        {describeError(failed, "Could not read the board's agents and repositories.")}
      </p>
    );
  }
  const agentNames = names(agentIds, agents);
  const repositoryNames = names(repositoryIds, repositories);

  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs">
      <span className="flex items-center gap-1 text-[var(--muted-foreground)]">
        <GitBranch size={11} /> Code
      </span>
      {repositoryNames.length > 0 ? (
        repositoryNames.map((name) => (
          <Badge key={name} tone="neutral">
            {name}
          </Badge>
        ))
      ) : (
        <span className="text-[var(--muted-foreground)]">none selected</span>
      )}
      <span className="ml-2 flex items-center gap-1 text-[var(--muted-foreground)]">
        <Bot size={11} /> Agents
      </span>
      {agentNames.length > 0 ? (
        agentNames.map((name) => (
          <Badge key={name} tone="brand">
            {name}
          </Badge>
        ))
      ) : (
        <span className="text-[var(--muted-foreground)]">any enabled agent</span>
      )}
    </div>
  );
}
