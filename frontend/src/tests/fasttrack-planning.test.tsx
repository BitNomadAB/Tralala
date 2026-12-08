import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { BriefApprove } from "@/features/loops/BriefApprove";
import { LoopEditDialog } from "@/features/loops/LoopEditDialog";
import { NewLoopDialog } from "@/features/loops/NewLoopDialog";
import { board } from "./msw/boards";
import { apiPath, ok } from "./msw/envelope";
import { BOARD_ID, LOOP, LOOP_PATH } from "./msw/loops";
import { server } from "./msw/server";
import { renderLoopPage } from "./renderLoopPage";

function renderNode(element: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/"]}>
          <Routes>
            <Route path="/" element={element} />
            <Route path="/boards/:boardId/loops/:loopId" element={<div>Loop opened</div>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

describe("Fasttrack Loop execution policy UI", () => {
  it("shows execution policy in NewLoopDialog on Fasttrack boards and hides it on Strict boards", async () => {
    const sent: unknown[] = [];
    server.use(
      http.post(apiPath(`/boards/${BOARD_ID}/loops`), async ({ request }) => {
        sent.push(await request.json());
        return ok({ ...LOOP, execution_policy: "autopilot" });
      }),
    );

    renderNode(
      <NewLoopDialog
        boardId={BOARD_ID}
        open
        onOpenChange={() => undefined}
        workflowMode="fasttrack"
        defaultExecutionPolicy="analysis_gate"
      />,
    );
    const user = userEvent.setup();

    const policy = screen.getByLabelText("Execution policy");
    expect(policy).toHaveValue("analysis_gate");
    await user.selectOptions(policy, "autopilot");
    await user.type(screen.getByLabelText("Name"), "Auto flow");
    await user.click(screen.getByRole("button", { name: "Create Loop" }));

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toEqual({ name: "Auto flow", execution_policy: "autopilot" });
  });

  it("omits execution policy in NewLoopDialog on Strict boards", () => {
    renderNode(
      <NewLoopDialog
        boardId={BOARD_ID}
        open
        onOpenChange={() => undefined}
        workflowMode="strict"
      />,
    );
    expect(screen.queryByLabelText("Execution policy")).not.toBeInTheDocument();
  });

  it("edits execution policy in LoopEditDialog on Fasttrack boards", async () => {
    const sent: unknown[] = [];
    server.use(
      http.patch(apiPath(LOOP_PATH), async ({ request }) => {
        sent.push(await request.json());
        return ok({ ...LOOP, execution_policy: "autopilot" });
      }),
    );

    renderNode(
      <LoopEditDialog
        boardId={BOARD_ID}
        loop={{ ...LOOP, execution_policy: "analysis_gate" }}
        workflowMode="fasttrack"
        onClose={() => undefined}
        onChanged={() => undefined}
      />,
    );
    const user = userEvent.setup();

    await user.selectOptions(screen.getByLabelText("Execution policy"), "autopilot");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ execution_policy: "autopilot" });
  });

  it("shows Autopilot chip in LoopHeader on Fasttrack autopilot Loops", async () => {
    const { header } = await renderLoopPage("", "draft", { execution_policy: "autopilot" }, [
      http.get(apiPath(`/boards/${BOARD_ID}`), () =>
        ok(board(BOARD_ID, "Fast", { workflow_mode: "fasttrack" })),
      ),
      http.get(apiPath(LOOP_PATH), () => ok({ ...LOOP, execution_policy: "autopilot" })),
    ]);
    expect(within(header).getByText("Fasttrack")).toBeInTheDocument();
    expect(within(header).getByText("Autopilot")).toBeInTheDocument();
  });

  it("shows Fasttrack auto-publish guidance under Approve analysis in BriefApprove", () => {
    render(
      <BriefApprove
        approval={{
          revisionNumber: 1,
          technicalRevisionNumber: 1,
          approved: false,
          disabled: false,
          fasttrackNote:
            "Fasttrack: approving this analysis publishes the next valid RoadMap automatically.",
          onApprove: () => undefined,
        }}
      />,
    );
    expect(
      screen.getByText(
        "Fasttrack: approving this analysis publishes the next valid RoadMap automatically.",
      ),
    ).toBeInTheDocument();
  });
});
