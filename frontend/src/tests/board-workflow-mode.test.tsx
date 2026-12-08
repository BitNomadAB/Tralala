import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { BoardTile } from "@/features/boards/BoardTile";
import { NewBoardDialog } from "@/features/boards/NewBoardDialog";
import { BoardLoopsPage } from "@/features/loops/BoardLoopsPage";
import { board } from "./msw/boards";
import { apiPath, ok } from "./msw/envelope";
import { BOARD_ID } from "./msw/loops";
import { server } from "./msw/server";
import { renderLoopPage } from "./renderLoopPage";

function renderAt(path: string, routePath: string, element: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path={routePath} element={element} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

describe("board workflow mode (Strict vs Fasttrack)", () => {
  it("creates a board in Fasttrack mode with autopilot default policy from NewBoardDialog", async () => {
    const sent: unknown[] = [];
    const created = board("board-new", "Fast project", {
      workflow_mode: "fasttrack",
      default_execution_policy: "autopilot",
    });
    server.use(
      http.get(apiPath("/templates"), () => ok({ items: [] })),
      http.get(apiPath("/agents"), () => ok([])),
      http.get(apiPath("/repositories"), () => ok([])),
      http.post(apiPath("/boards"), async ({ request }) => {
        sent.push(await request.json());
        return ok(created);
      }),
    );

    renderAt("/", "/", <NewBoardDialog open onOpenChange={() => undefined} />);
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Name"), "Fast project");
    expect(screen.getByRole("radio", { name: /^Strict/ })).toBeChecked();
    expect(screen.queryByLabelText("Default policy for new Loops")).not.toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: /^Fasttrack/ }));
    const policy = screen.getByLabelText("Default policy for new Loops");
    expect(policy).toHaveValue("analysis_gate");
    await user.selectOptions(policy, "autopilot");

    await user.click(screen.getByRole("button", { name: "Create board" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({
      name: "Fast project",
      workflow_mode: "fasttrack",
      default_execution_policy: "autopilot",
    });
  });

  it("shows Fasttrack in BoardHeader and resets default policy when switching back to Strict", async () => {
    const sent: unknown[] = [];
    const fastBoard = board("board-1", "Fast workspace", {
      workflow_mode: "fasttrack",
      default_execution_policy: "autopilot",
    });
    server.use(
      http.get(apiPath("/boards/board-1"), () => ok(fastBoard)),
      http.get(apiPath("/boards/board-1/loops"), () => ok([])),
      http.get(apiPath("/boards/board-1/loop-summaries"), () =>
        ok({ board_id: "board-1", loops: [], count: 0 }),
      ),
      http.get(apiPath("/boards/board-1/discussions"), () => ok({ items: [], total: 0 })),
      http.get(apiPath("/agents"), () => ok([])),
      http.get(apiPath("/repositories"), () => ok([])),
      http.patch(apiPath("/boards/board-1"), async ({ request }) => {
        sent.push(await request.json());
        return ok({
          ...fastBoard,
          workflow_mode: "strict",
          default_execution_policy: "analysis_gate",
        });
      }),
    );

    renderAt("/boards/board-1", "/boards/:boardId", <BoardLoopsPage />);
    const user = userEvent.setup();

    const heading = await screen.findByRole("heading", { level: 1, name: "Fast workspace" });
    const header = heading.closest("header");
    if (!header) throw new Error("expected board heading inside header");
    expect(within(header).getByText("Fasttrack")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Board actions" }));
    await user.click(screen.getByRole("menuitem", { name: "Edit board" }));

    expect(await screen.findByRole("radio", { name: /^Fasttrack/ })).toBeChecked();
    expect(screen.getByLabelText("Default policy for new Loops")).toHaveValue("autopilot");

    await user.click(screen.getByRole("radio", { name: /^Strict/ }));
    expect(screen.queryByLabelText("Default policy for new Loops")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save board" }));

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({
      workflow_mode: "strict",
      default_execution_policy: "analysis_gate",
    });
  });

  it("shows Fasttrack on BoardTile only for Fasttrack boards", () => {
    const strictBoard = board("b-strict", "Strict board");
    const fastBoard = board("b-fast", "Fast board", { workflow_mode: "fasttrack" });

    renderAt(
      "/",
      "/",
      <ul>
        <BoardTile
          board={strictBoard}
          summaries={undefined}
          onLifecycle={() => undefined}
          onDelete={() => undefined}
        />
        <BoardTile
          board={fastBoard}
          summaries={undefined}
          onLifecycle={() => undefined}
          onDelete={() => undefined}
        />
      </ul>,
    );

    const tiles = screen.getAllByRole("listitem");
    const strictTile = tiles[0];
    const fastTile = tiles[1];
    if (!strictTile || !fastTile) throw new Error("expected two board tiles");
    expect(within(strictTile).queryByText("Fasttrack")).not.toBeInTheDocument();
    expect(within(fastTile).getByText("Fasttrack")).toBeInTheDocument();
  });

  it("omits Fasttrack chip in LoopHeader on Strict boards", async () => {
    const strictLoop = await renderLoopPage("", "draft", {});
    expect(within(strictLoop.header).queryByText("Fasttrack")).not.toBeInTheDocument();
  });

  it("shows Fasttrack chip in LoopHeader on Fasttrack boards", async () => {
    const fastLoop = await renderLoopPage("", "draft", {}, [
      http.get(apiPath(`/boards/${BOARD_ID}`), () =>
        ok(board(BOARD_ID, "Fast board", { workflow_mode: "fasttrack" })),
      ),
    ]);
    expect(within(fastLoop.header).getByText("Fasttrack")).toBeInTheDocument();
  });
});
