import type { ReactNode } from "react";
import { answered, type Answerable } from "@/lib/answered";
import { cn } from "@/lib/utils";
import type { ViewHost } from "@/lib/viewHost";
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
 * A part of a view that loads together with a part whose Placeholder already says what loads: busy
 * and drawn like a Placeholder, but silent (no line, no announcement), so a screen reader hears the
 * view once. For the breadcrumbs over a Ticket that loads, a heading whose form loads beside it, the
 * app's frame while the page's own Placeholder is on its way.
 */
export function QuietPlaceholder({
  children,
  className,
}: {
  children: ReactNode;
  className?: string | undefined;
}) {
  return (
    <div aria-busy="true" data-slot="placeholder" data-quiet="" className={className}>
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

/** A page's title, the line of an h1; `className` sets its width or height. */
export function SkeletonHeading({ className }: { className?: string | undefined }) {
  return <Skeleton data-shape="heading" className={cn("h-7 w-72 max-w-full", className)} />;
}

/** Widths that make a row of names look like names, not like a ruler. */
const NAME_WIDTHS = ["w-28", "w-36", "w-20", "w-32"] as const;

/**
 * A breadcrumb's names before they are known: `count` short names with the faint slash between them
 * that `Breadcrumb` draws. Put it in a QuietPlaceholder as the breadcrumb's one crumb, and swap in
 * the real crumbs all at once when every name has come, so the line changes once.
 */
export function SkeletonCrumbs({
  count,
  className,
}: {
  count: number;
  className?: string | undefined;
}) {
  const crumbs = Array.from({ length: count }, (_, index) => ({
    key: `crumb-${String(index)}`,
    width: NAME_WIDTHS[index % NAME_WIDTHS.length],
  }));
  return (
    <div data-shape="crumbs" className={cn("flex items-center gap-2", className)}>
      {crumbs.map(({ key, width }, index) => (
        <div key={key} className="flex items-center gap-2">
          {index > 0 ? <span className="text-[var(--foreground-faint)]">/</span> : null}
          <Skeleton data-shape="crumb" className={cn("h-3.5", width)} />
        </div>
      ))}
    </div>
  );
}

/**
 * A row of tabs as `TabList` draws it, with their real labels, `selected` underlined: the labels are
 * known before the data, so the row stands where it will stay. Drawn only, never pressed.
 */
export function SkeletonTabs({
  labels,
  selected,
  className,
}: {
  labels: readonly string[];
  selected?: string | undefined;
  className?: string | undefined;
}) {
  return (
    <div
      data-shape="tabs"
      className={cn("flex gap-0.5 border-b border-[var(--border-soft)]", className)}
    >
      {labels.map((label) => (
        <span
          key={label}
          data-selected={label === selected ? "" : undefined}
          className={cn(
            "-mb-px border-b-2 border-transparent px-3 py-2 text-sm font-medium text-[var(--muted-foreground)]",
            label === selected && "border-[var(--primary)] text-[var(--foreground)]",
          )}
        >
          {label}
        </span>
      ))}
    </div>
  );
}

/** A form in a card: `fields` labels with their inputs, and the row of buttons under them. */
export function SkeletonForm({
  fields,
  className,
}: {
  fields: number;
  className?: string | undefined;
}) {
  const rows = Array.from({ length: fields }, (_, field) => `field-${String(field)}`);
  return (
    <div data-shape="form" className={cn("card-surface flex flex-col gap-4 p-5", className)}>
      {rows.map((row) => (
        <div key={row} data-shape="field" className="flex flex-col gap-1.5">
          <Skeleton className="h-3.5 w-24" />
          <Skeleton className="h-9 w-full" />
        </div>
      ))}
      <div className="flex justify-end gap-2 border-t border-[var(--border)] pt-3">
        <Skeleton className="h-9 w-20" />
        <Skeleton className="h-9 w-28" />
      </div>
    </div>
  );
}

/** A Kanban: `count` columns side by side, each a title and a few cards. */
export function SkeletonColumns({
  count,
  className,
}: {
  count: number;
  className?: string | undefined;
}) {
  const columns = Array.from({ length: count }, (_, column) => `column-${String(column)}`);
  return (
    <div data-shape="columns" className={cn("flex gap-3 overflow-hidden", className)}>
      {columns.map((column) => (
        <div
          key={column}
          data-shape="column"
          className="flex w-72 shrink-0 flex-col gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3"
        >
          <SkeletonLine className="w-1/3" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      ))}
    </div>
  );
}

/**
 * One record on its own, as a Ticket and a discussion show it: the head (its key, the title, a line
 * under it) over the main column and the rail beside it. On the record's page its head sits lower
 * than in the dialog over the Kanban.
 */
export function SkeletonDetail({ host }: { host: ViewHost }) {
  return (
    <div data-shape="detail">
      <div
        className={cn(
          "flex flex-col gap-2.5 border-b border-[var(--border-soft)] px-4 pb-5 sm:px-7",
          host === "page" ? "pt-6" : "pt-[18px]",
        )}
      >
        <SkeletonLine className="h-3.5 w-32" />
        <SkeletonHeading className="h-8 w-2/3" />
        <SkeletonLine className="w-1/2" />
      </div>
      <div className="grid grid-cols-1 gap-7 px-4 pb-10 pt-[26px] sm:px-7 min-[860px]:grid-cols-[minmax(0,1fr)_280px] min-[860px]:gap-11">
        <div className="flex min-w-0 flex-col gap-3">
          <SkeletonLine className="h-5 w-1/4" />
          <SkeletonLine />
          <SkeletonLine className="w-5/6" />
          <SkeletonCard />
        </div>
        <SkeletonRows count={4} />
      </div>
    </div>
  );
}

/**
 * A page whose kind is not known yet: a title, a line under it and two cards. The app draws it
 * while it reads the session and while a page's code loads, in the place where the page's own frame
 * will stand.
 */
export function SkeletonPage({ className }: { className?: string | undefined }) {
  return (
    <div data-shape="page" className={cn("flex flex-col gap-6", className)}>
      <div className="flex flex-col gap-2">
        <SkeletonHeading />
        <SkeletonLine className="w-1/2" />
      </div>
      <SkeletonCard />
      <SkeletonCard />
    </div>
  );
}
