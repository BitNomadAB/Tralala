import {
  Placeholder,
  SkeletonCard,
  SkeletonColumns,
  SkeletonHeading,
  SkeletonLine,
  SkeletonTabs,
} from "@/components/ui/placeholder";
import type { LoopTab } from "./loopNextAction";
import { TAB_LABELS, TAB_ROW } from "./useLoopView";

/**
 * The Loop page's frame while the board and the Loop load: the line back to the board, the name
 * and the chips under it, the row of tabs with the tab the address names, and the Kanban's columns
 * (or a card for another tab) in the places the page draws them. One Placeholder, so a screen
 * reader hears "Loading the Loop…" once.
 */
export function LoopPagePlaceholder({ tab }: { tab: LoopTab }) {
  return (
    <section className="flex min-h-[calc(100vh-7rem)] flex-col">
      <Placeholder what="the Loop">
        <SkeletonLine className="h-3 w-48" />
        <div className="flex flex-col gap-2">
          <SkeletonHeading className="h-[27px] w-80" />
          <SkeletonLine className="h-6 w-72" />
        </div>
        <SkeletonTabs labels={TAB_ROW} selected={TAB_LABELS[tab]} className="mb-1" />
        {tab === "kanban" ? <SkeletonColumns count={3} /> : <SkeletonCard />}
      </Placeholder>
    </section>
  );
}
