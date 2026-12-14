import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { LoopKanban } from "@/features/loops/LoopKanban";
import { keys, useLists } from "@/lib/queries";
import type { BoardList } from "@/lib/types";
import { isRecord } from "./msw/cards";
import { apiPath, failure, ok, requestPath } from "./msw/envelope";
import { BOARD_ID, LOOP_ID, LOOP_PATH } from "./msw/loops";
import { server } from "./msw/server";
import { column } from "./msw/ticketView";

/** The Loop's columns as a small server keeps them, with the mark on Review, and every write. */
function columnServer(refuse = false) {
  const state = {
    lists: [
      column("list-1", "Backlog", 0, 0),
      column("list-2", "In Progress", 1, 0),
      column("list-4", "Review", 2, 0, true),
      column("list-3", "Done", 3, 0),
    ],
    writes: [] as { route: string; body: unknown }[],
  };
  server.use(
    http.get(apiPath(`${LOOP_PATH}/lists`), () => ok(state.lists)),
    http.get(apiPath(`${LOOP_PATH}/cards`), () => ok([])),
    http.patch(apiPath(`${LOOP_PATH}/lists/:listId`), async ({ request, params }) => {
      const body: unknown = await request.json();
      state.writes.push({ route: `PATCH ${requestPath(request)}`, body });
      if (refuse) {
        return failure(409, "review_column_invalid", "Restore the column first");
      }
      if (!isRecord(body) || typeof body.is_review !== "boolean") {
        return failure(422, "validation_error", "Expected is_review");
      }
      const mark = body.is_review;
      // The server moves the mark: the column that had it loses it in the same write.
      state.lists = state.lists.map((list) =>
        list.id === params.listId
          ? { ...list, is_review: mark }
          : mark
            ? { ...list, is_review: false }
            : list,
      );
      return ok(state.lists.find((list) => list.id === params.listId));
    }),
  );
  return state;
}

/** The Kanban over the Loop's columns as the server answers them, fetched again on a change. */
function Columns({ readOnly }: { readOnly: boolean }) {
  const client = useQueryClient();
  const lists = useLists(BOARD_ID, LOOP_ID);
  if (!lists.data) return null;
  return (
    <LoopKanban
      boardId={BOARD_ID}
      loopId={LOOP_ID}
      lists={lists.data}
      cardsByList={{}}
      matchingIds={null}
      readOnly={readOnly}
      onOpenCard={() => undefined}
      onListsChanged={() =>
        void client.invalidateQueries({ queryKey: keys.lists(BOARD_ID, LOOP_ID) })
      }
      onCardsChanged={() => undefined}
    >
      {null}
    </LoopKanban>
  );
}

async function renderColumns(readOnly = false) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <Columns readOnly={readOnly} />
      </ToastProvider>
    </QueryClientProvider>,
  );
  await screen.findByRole("region", { name: "Column Backlog" });
  return userEvent.setup();
}

const columnNamed = (name: string) =>
  screen.getByRole("region", { name: new RegExp(`^Column ${name}`) });

async function openMenu(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(screen.getByRole("button", { name: `Column actions for ${name}` }));
}

function marked(lists: readonly BoardList[]): string[] {
  return lists.filter((list) => list.is_review).map((list) => list.name);
}

describe("choosing the Loop's review column", () => {
  it("shows which column is the review column, and its menu clears the mark", async () => {
    columnServer();
    const user = await renderColumns();
    const review = screen.getByRole("region", { name: "Column Review, the review column" });
    expect(within(review).getByText("Review column")).toBeInTheDocument();
    expect(within(columnNamed("Backlog")).queryByText("Review column")).toBeNull();
    await openMenu(user, "Review");
    expect(screen.getByRole("menuitem", { name: "Clear review column" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /Make review column/ })).toBeNull();
  });

  it("moves the mark to another column", async () => {
    const state = columnServer();
    const user = await renderColumns();
    await openMenu(user, "Backlog");
    await user.click(screen.getByRole("menuitem", { name: "Make review column" }));
    await screen.findByRole("region", { name: "Column Backlog, the review column" });
    expect(screen.getByRole("region", { name: "Column Review" })).toBeInTheDocument();
    expect(state.writes).toEqual([
      { route: `PATCH ${LOOP_PATH}/lists/list-1`, body: { is_review: true } },
    ]);
    expect(marked(state.lists)).toEqual(["Backlog"]);
  });

  it("clears the mark, leaving no review column", async () => {
    const state = columnServer();
    const user = await renderColumns();
    await openMenu(user, "Review");
    await user.click(screen.getByRole("menuitem", { name: "Clear review column" }));
    await screen.findByRole("region", { name: "Column Review" });
    expect(screen.queryByText("Review column")).toBeNull();
    expect(state.writes).toEqual([
      { route: `PATCH ${LOOP_PATH}/lists/list-4`, body: { is_review: false } },
    ]);
  });

  it("never offers a column named Done, and says why", async () => {
    const state = columnServer();
    const user = await renderColumns();
    await openMenu(user, "Done");
    const item = screen.getByRole("menuitem", {
      name: "Make review column: A column named Done cannot be the review column",
    });
    expect(item).toHaveAttribute("aria-disabled", "true");
    await user.click(item);
    expect(state.writes).toEqual([]);
  });

  it("changes nothing in a read-only Loop", async () => {
    const state = columnServer();
    const user = await renderColumns(true);
    await openMenu(user, "Review");
    expect(
      screen.getByRole("menuitem", { name: "Clear review column: The Loop is read-only" }),
    ).toHaveAttribute("aria-disabled", "true");
    await user.keyboard("{Escape}");
    await openMenu(user, "Backlog");
    await user.click(
      screen.getByRole("menuitem", { name: "Make review column: The Loop is read-only" }),
    );
    expect(state.writes).toEqual([]);
  });

  it("says why the server refused the change, and keeps the mark where the server has it", async () => {
    const state = columnServer(true);
    const user = await renderColumns();
    await openMenu(user, "Backlog");
    await user.click(screen.getByRole("menuitem", { name: "Make review column" }));
    expect(await screen.findByText("Could not change the review column")).toBeInTheDocument();
    expect(screen.getByText("Restore the column first")).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByRole("region", { name: "Column Review, the review column" }),
      ).toBeInTheDocument(),
    );
    expect(marked(state.lists)).toEqual(["Review"]);
  });
});
