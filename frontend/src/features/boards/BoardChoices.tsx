import type { ReactNode } from "react";
import { Placeholder, SkeletonLine } from "@/components/ui/placeholder";
import { answered, type Answerable } from "@/lib/answered";
import { useAgentChoices, useRepositoryChoices } from "./useBoardChoices";

/** One part of a board's form: a one-line field, a text area, or a list of checkboxes. */
export type BoardFormPart = "field" | "text" | "list";

/** A label over its control, in the sizes the form draws them. */
function PartShape({ part }: { part: BoardFormPart }) {
  if (part === "list") {
    return (
      <div className="flex flex-col gap-1.5">
        <SkeletonLine className="h-3.5 w-24" />
        <SkeletonLine className="h-3.5 w-80 max-w-full" />
        <SkeletonLine className="h-20" />
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-1.5">
      <SkeletonLine className="h-3.5 w-24" />
      <SkeletonLine className={part === "text" ? "h-24" : "h-9"} />
    </div>
  );
}

/**
 * A board's form in a dialog while the lists it offers (templates, repositories, agents) load: its
 * `parts` in order and the row of buttons under them. The form is drawn once every list has come,
 * so its buttons appear where they stay instead of moving down as each list fills in.
 */
function BoardFormPlaceholder({ what, parts }: { what: string; parts: readonly BoardFormPart[] }) {
  return (
    <Placeholder what={what}>
      {parts.map((part, index) => (
        // The parts never change order while the placeholder stands.
        <PartShape key={`${part}-${String(index)}`} part={part} />
      ))}
      <div className="flex justify-end gap-2">
        <SkeletonLine className="h-9 w-20" />
        <SkeletonLine className="h-9 w-32" />
      </div>
    </Placeholder>
  );
}

/** The lists a board's form offers, answered: what the pickers take. */
export interface BoardChoices {
  repositories: ReturnType<typeof useRepositoryChoices>;
  agents: ReturnType<typeof useAgentChoices>;
}

/**
 * A board's form once the repositories and the agents it offers, and the queries in `also` (the
 * templates), have answered; until then its placeholder in `parts`. Rendered inside the open
 * dialog, so the lists are asked for when a person opens it, not by the page under it.
 */
export function WithBoardChoices({
  what,
  parts,
  also = [],
  children,
}: {
  what: string;
  parts: readonly BoardFormPart[];
  also?: readonly Answerable[] | undefined;
  children: (choices: BoardChoices) => ReactNode;
}) {
  const repositories = useRepositoryChoices();
  const agents = useAgentChoices();
  if (!answered(repositories, agents, ...also)) {
    return <BoardFormPlaceholder what={what} parts={parts} />;
  }
  return children({ repositories, agents });
}
