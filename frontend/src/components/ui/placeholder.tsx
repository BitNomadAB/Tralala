import type { ReactNode } from "react";
import { answered, type Answerable } from "@/lib/answered";
import { cn } from "@/lib/utils";
import { Skeleton } from "./skeleton";
import { useAnnounceWhen } from "./useAnnounce";

/**
 * Stands in for a section whose data has not come yet: the shapes of what will show, drawn with
 * shadcn's Skeleton. The section says it is busy (`aria-busy`), the shapes are hidden from screen
 * readers, and one hidden line says what is loading. The announcer reads that line once as the
 * placeholder appears (WCAG 4.1.3), as it reads PlanBusy's phases; the line also stays in the
 * section for a reader who moves through the page. The shapes pulse only where motion is welcome.
 *
 * `what` names the content, not the action: `what="the Tickets"` reads "Loading the Tickets…".
 * The loading words live here, so no view writes its own.
 */
export function Placeholder({
  what,
  children,
  className,
}: {
  what: string;
  children: ReactNode;
  className?: string | undefined;
}) {
  const text = `Loading ${what}…`;
  useAnnounceWhen(true, text);
  return (
    <div aria-busy="true" data-slot="placeholder" className={className}>
      <span className="sr-only">{text}</span>
      <div aria-hidden="true" className="flex flex-col gap-3">
        {children}
      </div>
    </div>
  );
}

/**
 * Draws `shape` in a Placeholder until every query has answered (`answered` in @/lib/answered),
 * then what `children` returns. `children` is a function, so nothing in it reads a query's data,
 * or a default in its place, before the data has come.
 */
export function WhenAnswered({
  queries,
  what,
  shape,
  children,
}: {
  queries: readonly Answerable[];
  what: string;
  shape: ReactNode;
  children: () => ReactNode;
}) {
  if (!answered(...queries)) return <Placeholder what={what}>{shape}</Placeholder>;
  return children();
}

/** One line of text; `className` sets its width (`w-2/3`) or height. */
export function SkeletonLine({ className }: { className?: string | undefined }) {
  return <Skeleton data-shape="line" className={cn("h-4 w-full", className)} />;
}

/** A list of `count` rows, as a list of Tickets or discussions draws them. */
export function SkeletonRows({
  count,
  className,
}: {
  count: number;
  className?: string | undefined;
}) {
  const rows = Array.from({ length: count }, (_, row) => `row-${String(row)}`);
  return (
    <div data-shape="rows" className={cn("flex flex-col gap-2", className)}>
      {rows.map((row) => (
        <Skeleton key={row} data-shape="row" className="h-10 w-full" />
      ))}
    </div>
  );
}

/** A card: a title line and two lines of text inside a bordered surface. */
export function SkeletonCard({ className }: { className?: string | undefined }) {
  return (
    <div
      data-shape="card"
      className={cn(
        "flex flex-col gap-3 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4",
        className,
      )}
    >
      <SkeletonLine className="h-5 w-1/3" />
      <SkeletonLine />
      <SkeletonLine className="w-2/3" />
    </div>
  );
}
