import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { LoopCompletionDialog } from "@/features/loops/LoopCompletionDialog";
import type { Loop, OpenDeliveryTicket, QaCycle } from "@/lib/types";
import { summary } from "./msw/boards";
import { isRecord } from "./msw/cards";
import { apiPath, ok } from "./msw/envelope";
import { heldAnswers, type HeldAnswers } from "./msw/held";
import { BOARD_ID, LOOP, LOOP_ID, LOOP_PATH, NOW } from "./msw/loops";
import { server } from "./msw/server";
import { READINESS } from "./msw/ticketView";

const OPEN: OpenDeliveryTicket[] = [
  {
    id: "card-7",
    ticket_key: "SES-1-PH02-003",
    title: "Switch payments off",
    completed_at: null,
    archived_at: null,
  },
];

const CYCLE: QaCycle = {
  id: "cycle-1",
  loop_id: LOOP_ID,
  cycle_number: 1,
  status: "pending",
  card_id: "card-qa",
  instruction_revision: 1,
  delivery_baseline: "",
  ai_instructions: {},
  human_instructions: { scenarios: [{ id: "S1", title: "Sign in" }] },
  results: [],
  created_at: NOW,
  updated_at: NOW,
  decided_at: null,
  decision_note: "",
};

type Held = "readiness" | "summaries" | "qa";

/**
 * The completion dialog over `loop`, with the answers named in `held` kept back until the test
 * releases them. The readiness lists `OPEN`, the summaries two POC decisions not answered, and every
 * QA decision sent is kept in `decisions`.
 */
function openDialog(loop: Loop, held: readonly Held[]) {
  const answers = heldAnswers();
  const decisions: Record<string, unknown>[] = [];
  const holding = async (which: Held) => {
    if (held.includes(which)) await answers.wait();
  };
  server.use(
    http.get(apiPath(`${LOOP_PATH}/readiness`), async () => {
      await holding("readiness");
      return ok({ ...READINESS, open_delivery: OPEN });
    }),
    http.get(apiPath(`/boards/${BOARD_ID}/loop-summaries`), async () => {
      await holding("summaries");
      const loops = [
        summary(LOOP_ID, loop.name, {
          poc_decisions: { open: 2, built_on_open: 0, missing_open: 0, due: 0, answered: 0 },
        }),
      ];
      return ok({ board_id: BOARD_ID, loops, count: loops.length });
    }),
    http.get(apiPath(`${LOOP_PATH}/documents`), () =>
      ok({ loop_id: LOOP_ID, loop_version: 1, documents: LOOP.documents, approvals: {} }),
    ),
    http.get(apiPath(`${LOOP_PATH}/qa`), async () => {
      await holding("qa");
      return ok(CYCLE);
    }),
    http.post(apiPath(`${LOOP_PATH}/qa/decision`), async ({ request }) => {
      const body: unknown = await request.json();
      if (isRecord(body)) decisions.push(body);
      return ok({});
    }),
  );
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter>
          <LoopCompletionDialog
            boardId={BOARD_ID}
            loop={loop}
            open
            isHuman
            onClose={() => undefined}
            onChanged={() => undefined}
          />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { answers, decisions, user: userEvent.setup() };
}

/** Waits until a request is held, so the dialog stands as it does before it answers. */
async function whileHeld(answers: HeldAnswers) {
  await waitFor(() => {
    expect(answers.holding()).toBeGreaterThan(0);
  });
}

const button = (name: string) => screen.queryByRole("button", { name });

const IN_QA: Loop = {
  ...LOOP,
  stage: "awaiting_qa",
  qa: { cycle_id: "cycle-1", cycle_number: 1, status: "pending", card_id: "card-qa", open: true },
};

describe("the dialogs that close a Loop while what they decide on has not answered", () => {
  it("offers no QA decision before the QA cycle has answered, then sends the cycle's id", async () => {
    const { answers, decisions, user } = openDialog(IN_QA, ["qa"]);
    await whileHeld(answers);

    expect(button("Reject QA")).toBeNull();
    expect(button("Accept QA and complete")).toBeNull();
    expect(screen.queryByRole("combobox", { name: /not applicable/ })).toBeNull();
    expect(screen.getByText("Loading what is still open and the QA cycle…")).toBeInTheDocument();

    answers.release();
    await user.click(await screen.findByRole("button", { name: "Reject QA" }));
    await waitFor(() => {
      expect(decisions).toHaveLength(1);
    });
    expect(decisions[0]).toMatchObject({ cycle_id: "cycle-1", decision: "rejected" });
  });

  it("offers Accept only once the open Tickets and POC decisions are in, with their warnings", async () => {
    const { answers } = openDialog({ ...LOOP, stage: "in_progress" }, ["readiness", "summaries"]);
    await whileHeld(answers);

    expect(button("Accept implementation")).toBeNull();
    expect(
      screen.queryByText("1 delivery Ticket is not completed. Say for each whether it is done."),
    ).toBeNull();
    expect(screen.getByText("Loading what is still open…")).toBeInTheDocument();

    answers.release();
    const accept = await screen.findByRole("button", { name: "Accept implementation" });
    // The warnings came with the button, not after it: it is held by the open Ticket already.
    const reason = screen.getByText(
      "1 delivery Ticket is not completed. Say for each whether it is done.",
    );
    expect(accept).toHaveAttribute("aria-disabled", "true");
    expect(accept).toHaveAttribute("aria-describedby", reason.id);
    expect(screen.getByText(/2 POC decisions are not answered\./)).toBeInTheDocument();
  });

  it("offers Close only once the open Tickets are in", async () => {
    const { answers } = openDialog({ ...LOOP, stage: "in_progress", without_plan: true }, [
      "readiness",
    ]);
    await whileHeld(answers);

    expect(button("Close the Loop")).toBeNull();
    expect(screen.getByText("Loading what is still open…")).toBeInTheDocument();

    answers.release();
    const close = await screen.findByRole("button", { name: "Close the Loop" });
    expect(close).toHaveAttribute("aria-disabled", "true");
    expect(
      screen.getByText("1 delivery Ticket is not completed. Say for each whether it is done."),
    ).toBeInTheDocument();
  });
});
