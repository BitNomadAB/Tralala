import { Placeholder, SkeletonLine } from "@/components/ui/placeholder";

/**
 * The place of the agents to choose while they load, in "Ask the agents" and "New discussion": a
 * row of chips, and the dialog says once that the agents load.
 */
export function AgentsPending() {
  return (
    <Placeholder what="the agents">
      <div data-shape="chips" className="flex flex-wrap gap-2">
        <SkeletonLine className="h-8 w-28 rounded-full" />
        <SkeletonLine className="h-8 w-36 rounded-full" />
        <SkeletonLine className="h-8 w-24 rounded-full" />
      </div>
    </Placeholder>
  );
}
