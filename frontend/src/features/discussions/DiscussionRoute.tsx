import { useState } from "react";
import { HeldButton } from "@/components/ui/held-button";
import { Placeholder, SkeletonLine } from "@/components/ui/placeholder";
import { SelectMenu, type SelectMenuOption } from "@/components/ui/select-menu";
import type { Discussion, DiscussionRoute as Route } from "@/lib/types";
import {
  CHANGE_ROUTE,
  KEEP,
  NO_ROUTE,
  NOT_ROUTED,
  ROUTE_TO,
  ROUTED_TO,
  routeChoice,
  routedNames,
  routeSource,
} from "./routeRules";
import { useDiscussionRoute } from "./useDiscussionRoute";

/**
 * A global thread's place in its head: one plain line on where the organisation's roles stand
 * (`roles.message`, for example that no role is set up), then "Routed to" with the names the
 * route holds (or that it stays global) and who set it. "Change route" turns into the choice of a
 * project board, or no route; the choice is saved at once. Until the boards have come, Change route
 * stays where it is, held (so it keeps the focus), and the choice's place says once that the boards
 * load. Only a global thread has either line; on any other board this shows nothing.
 */
export function DiscussionRouteLine({
  boardId,
  discussion,
}: {
  boardId: string;
  discussion: Discussion;
}) {
  const { roles, route } = discussion;
  if (!roles && !route) return null;
  return (
    <div className="mt-1.5 grid gap-1 text-[13.5px]">
      {roles ? <p className="m-0 text-[var(--muted-foreground)]">{roles.message}</p> : null}
      {route ? <RouteRow boardId={boardId} discussionId={discussion.id} route={route} /> : null}
    </div>
  );
}

function RouteRow({
  boardId,
  discussionId,
  route,
}: {
  boardId: string;
  discussionId: string;
  route: Route;
}) {
  const [choosing, setChoosing] = useState(false);
  const change = useDiscussionRoute(boardId, discussionId, choosing);
  const names = routedNames(route);
  const source = routeSource(route);
  const current = routeChoice(route);
  const options: SelectMenuOption<string>[] = [
    { value: "", label: NO_ROUTE },
    ...(current === KEEP ? [{ value: KEEP, label: names ?? "" }] : []),
    ...change.boards.map((board) => ({ value: board.id, label: board.name })),
  ];
  // The board on the route stays a choice while the list is read or if it is no longer listed.
  const first = route.boards[0];
  if (first && !options.some((option) => option.value === first.id)) {
    options.push({ value: first.id, label: first.name });
  }
  return (
    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
      <p className="m-0 text-[var(--foreground)]">
        {names ? (
          <>
            {ROUTED_TO} <b className="font-semibold">{names}</b>
          </>
        ) : (
          NOT_ROUTED
        )}
        {names && source ? (
          <span className="text-[var(--muted-foreground)]"> · {source}</span>
        ) : null}
      </p>
      {choosing && !change.loading ? (
        <SelectMenu
          label={ROUTE_TO}
          value={current}
          options={options}
          defaultOpen
          disabled={change.busy}
          onChange={(next) => {
            if (next !== KEEP) change.save(next);
          }}
          onClose={() => {
            setChoosing(false);
          }}
          className="min-w-[14rem]"
        />
      ) : (
        <>
          <HeldButton
            variant="quiet"
            size="sm"
            held={choosing}
            disabled={change.busy}
            onClick={() => {
              setChoosing(true);
            }}
          >
            {CHANGE_ROUTE}
          </HeldButton>
          {choosing ? (
            <Placeholder what="the boards">
              <SkeletonLine className="h-8 w-56" />
            </Placeholder>
          ) : null}
        </>
      )}
    </div>
  );
}
