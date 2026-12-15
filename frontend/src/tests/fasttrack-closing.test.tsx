import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { HumanActionsBanner } from "@/features/loops/HumanActionsBanner";
import { LoopCompletionDialog } from "@/features/loops/LoopCompletionDialog";
import { PocDecisionsPanel } from "@/features/loops/PocDecisionsPanel";
import type { PlanTicketView, PocDecision } from "@/lib/types";
import { apiPath, ok } from "./msw/envelope";
import { BOARD_ID, DOCUMENTS, LOOP, LOOP_PATH } from "./msw/loops";
import { server } from "./msw/server";

function renderNode(element: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MemoryRouter>{element}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

const PLANNED_LOOP = {
  ...LOOP,
  stage: "in_progress" as const,
  without_plan: false,
  qa: null,
};

function mockClosingQueries(open: number, missingOpen = 0) {
  server.use(
    http.get(apiPath(`${LOOP_PATH}/readiness`), () =>
      ok({
        loop_id: LOOP.id,
        stage: "in_progress",
        execution_allowed: true,
        blocked_reason: null,
        items: [],
        phases: [],
        unplanned: [],
        open_delivery: [],
      }),
    ),
    http.get(apiPath(`${LOOP_PATH}/documents`), () =>
      ok({
        loop_id: LOOP.id,
        loop_version: LOOP.version,
        documents: DOCUMENTS,
        approvals: {},
      }),
    ),
    http.get(apiPath(`/boards/${BOARD_ID}/loop-summaries`), () =>
      ok({
        board_id: BOARD_ID,
        workflow_mode: "fasttrack",
        default_execution_policy: "analysis_gate",
        loops: [
          {
            id: LOOP.id,
            key: LOOP.key,
            name: LOOP.name,
            stage: "in_progress",
            execution_policy: "analysis_gate",
            without_plan: false,
            waiting_for: "person",
            next_action: "accept_implementation",
            decision_link: null,
            tickets: { total: 1, completed: 1, ready: 0, blocked: 0, needs_input: 0 },
            human_tickets: { total: 0, ready: 0, blocked: 0 },
            qa_cycles: 0,
            poc_decisions: {
              open,
              built_on_open: 0,
              missing_open: missingOpen,
              due: 0,
              answered: 0,
            },
            unreported: [],
          },
        ],
      }),
    ),
  );
}

function pocItem(id: string, kind: "decision" | "missing", status: "open" | "ok"): PocDecision {
  return {
    id,
    key: `L-1-POC-${id}`,
    loop_id: LOOP.id,
    card_id: null,
    ticket_key: null,
    ticket_title: null,
    phase_number: null,
    phase_complete: null,
    kind,
    title: `Title ${id}`,
    chosen: "Chosen option.",
    reason: "Reason.",
    alternative: kind === "decision" ? "Other option." : "",
    change_path: "Change later.",
    missing: kind === "missing" ? "Need account." : "",
    builds_on: "",
    built_on: false,
    details: "",
    status,
    feedback: "",
    feedback_ticket: null,
    due: false,
    created_at: "2026-12-08T10:00:00Z",
    created_by: { name: "Bot", type: "agent" },
    answered_at: status === "ok" ? "2026-12-08T11:00:00Z" : null,
    answered_by_name: status === "ok" ? "Ada" : null,
    taken_through: null,
  };
}

function humanTicket(id: string, key: string): PlanTicketView {
  return {
    id,
    key,
    title: `Manual step ${key}`,
    phase_id: "p-1",
    phase_number: 1,
    objective: "",
    instructions: "",
    required_actor: "human",
    execution_mode: "normal",
    acceptance_criteria: [],
    expected_evidence: [],
    human_action_reason: "Human check",
    human_instructions: "Confirm",
    prerequisite_ticket_ids: [],
    prerequisite_phase_ids: [],
    card_id: id,
    completed_at: null,
    ready: true,
    blockers: [],
    awaiting_confirmation: false,
    confirmations: [],
    human_action_required: true,
    downstream_phase_numbers: [],
    workplace: "outside",
    waiting_for: "nothing",
    state: "ready",
  };
}

describe("Fasttrack closing and bulk actions UI", () => {
  it("shows one-click close and pre-checked POC checkbox on Fasttrack boards", async () => {
    mockClosingQueries(3, 1);
    const sent: unknown[] = [];
    server.use(
      http.post(apiPath(`${LOOP_PATH}/completion`), async ({ request }) => {
        sent.push(await request.json());
        return ok({ id: "hist-1", qa_status: "fasttrack_verified" });
      }),
    );

    const onChanged = vi.fn();
    renderNode(
      <LoopCompletionDialog
        boardId={BOARD_ID}
        loop={PLANNED_LOOP}
        workflowMode="fasttrack"
        open
        isHuman
        onClose={() => undefined}
        onChanged={onChanged}
      />,
    );

    const closeButton = await screen.findByRole("button", { name: "Close Loop (verified)" });
    expect(screen.queryByLabelText("QA status")).toBeNull();
    expect(screen.getByRole("button", { name: "Start formal QA" })).toBeInTheDocument();
    const pocBox = screen.getByLabelText(/Approve open POC decisions \(2\)/);
    expect(pocBox).toBeChecked();

    const user = userEvent.setup();
    await user.click(closeButton);

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({
      version: PLANNED_LOOP.version,
      accepted: true,
      qa_status: "fasttrack_verified",
      accept_open_poc_decisions: true,
    });
    expect(onChanged).toHaveBeenCalledTimes(1);
  });

  it("keeps formal QA dropdown unchanged on Strict boards", async () => {
    mockClosingQueries(1, 0);
    renderNode(
      <LoopCompletionDialog
        boardId={BOARD_ID}
        loop={PLANNED_LOOP}
        workflowMode="strict"
        open
        isHuman
        onClose={() => undefined}
        onChanged={() => undefined}
      />,
    );

    expect(await screen.findByLabelText("QA status")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Accept implementation" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Close Loop (verified)" })).toBeNull();
  });

  it("approves all open POC decisions from PocDecisionsPanel without dismissing missing items", async () => {
    const bulkCalls: unknown[] = [];
    server.use(
      http.get(apiPath(`${LOOP_PATH}/poc-decisions`), () =>
        ok({
          items: [
            pocItem("1", "decision", "open"),
            pocItem("2", "decision", "open"),
            pocItem("3", "missing", "open"),
          ],
          counts: { open: 3, built_on_open: 0, missing_open: 1, due: 0, answered: 0 },
        }),
      ),
      http.post(apiPath(`${LOOP_PATH}/poc-decisions/answer-all`), async ({ request }) => {
        bulkCalls.push(await request.json());
        return ok({
          answered_count: 2,
          answered_keys: ["L-1-POC-1", "L-1-POC-2"],
          counts: { open: 1, built_on_open: 0, missing_open: 1, due: 0, answered: 2 },
        });
      }),
    );

    const onChanged = vi.fn();
    renderNode(
      <PocDecisionsPanel boardId={BOARD_ID} loopId={LOOP.id} canAnswer onChanged={onChanged} />,
    );

    const button = await screen.findByRole("button", { name: "Approve all open (2)" });
    await userEvent.setup().click(button);

    await waitFor(() => expect(bulkCalls).toEqual([{ include_missing: false }]));
    expect(onChanged).toHaveBeenCalledTimes(1);
  });

  it("offers Confirm all ready when multiple human Tickets wait in the Loop", async () => {
    let called = 0;
    server.use(
      http.post(apiPath(`${LOOP_PATH}/confirm-all`), () => {
        called += 1;
        return ok({
          confirmed_count: 2,
          confirmed: [
            { id: "h-1", ticket_key: "L-1-P01-001", title: "Step 1" },
            { id: "h-2", ticket_key: "L-1-P01-002", title: "Step 2" },
          ],
          blocked: [],
        });
      }),
    );

    const onChanged = vi.fn();
    renderNode(
      <HumanActionsBanner
        boardId={BOARD_ID}
        loopId={LOOP.id}
        items={[humanTicket("h-1", "L-1-P01-001"), humanTicket("h-2", "L-1-P01-002")]}
        canConfirm
        onChanged={onChanged}
      />,
    );

    await userEvent.setup().click(screen.getByRole("button", { name: "Confirm all ready (2)" }));
    await waitFor(() => expect(called).toBe(1));
    expect(onChanged).toHaveBeenCalledTimes(1);
  });
});
