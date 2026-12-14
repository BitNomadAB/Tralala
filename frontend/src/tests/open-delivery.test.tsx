import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { LoopCompletionDialog } from "@/features/loops/LoopCompletionDialog";
import type { LoopReadiness, OpenDeliveryTicket, UnplannedTicket } from "@/lib/types";
import { isRecord } from "./msw/cards";
import { apiPath, failure, ok } from "./msw/envelope";
import { BOARD_ID, closingDialogReads, LOOP, LOOP_PATH, NOW } from "./msw/loops";
import { server } from "./msw/server";
import { READINESS } from "./msw/ticketView";

/** An open Ticket as readiness lists it among the ones added by hand. */
function unplannedOf(ticket: OpenDeliveryTicket): UnplannedTicket {
  return {
    id: ticket.id,
    key: ticket.ticket_key,
    title: ticket.title,
    completed_at: ticket.completed_at,
    archived_at: ticket.archived_at,
    workplace: "unknown",
    waiting_for: "nothing",
    state: "ready",
  };
}

const OPEN: OpenDeliveryTicket[] = [
  {
    id: "card-7",
    ticket_key: "SES-1-PH02-003",
    title: "Switch payments off",
    completed_at: null,
    archived_at: null,
  },
  {
    id: "card-8",
    ticket_key: "SES-1-PH03-001",
    title: "Write the runbook",
    completed_at: null,
    archived_at: NOW,
  },
];

/**
 * The dialog over a Loop whose readiness lists `open`, and every acceptance it sends. A Loop
 * `withoutPlan` has its open Tickets among the ones added by hand too, as the server lists them.
 */
function renderDialog(open: OpenDeliveryTicket[], { isHuman = true, withoutPlan = false } = {}) {
  const readiness: LoopReadiness = {
    ...READINESS,
    open_delivery: open,
    unplanned: withoutPlan ? open.map(unplannedOf) : READINESS.unplanned,
  };
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get(apiPath(`${LOOP_PATH}/readiness`), () => ok(readiness)),
    http.post(apiPath(`${LOOP_PATH}/completion`), async ({ request }) => {
      const body: unknown = await request.json();
      if (isRecord(body)) sent.push(body);
      return ok({});
    }),
    ...closingDialogReads(),
  );
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <LoopCompletionDialog
          boardId={BOARD_ID}
          loop={{ ...LOOP, stage: "in_progress", without_plan: withoutPlan }}
          open
          isHuman={isHuman}
          onClose={() => undefined}
          onChanged={() => undefined}
        />
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { sent, user: userEvent.setup() };
}

const accept = () => screen.getByRole("button", { name: "Accept implementation" });

/** The Done and Not done choices of the Ticket whose key and title match `name`. */
function choicesOf(name: RegExp) {
  const group = within(screen.getByRole("radiogroup", { name }));
  return {
    done: group.getByRole("radio", { name: "Done" }),
    notDone: group.getByRole("radio", { name: "Not done" }),
  };
}

const UNDECIDED = "2 delivery Tickets are not completed. Say for each whether it is done.";

describe("accepting the implementation with delivery Tickets that are not completed", () => {
  it("names them and holds Accept up until each one has an answer", async () => {
    const { sent, user } = renderDialog(OPEN);
    const reason = await screen.findByText(UNDECIDED);
    expect(
      screen.getByRole("radiogroup", { name: "SES-1-PH02-003 Switch payments off" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("radiogroup", { name: /^SES-1-PH03-001 Write the runbook\s*\(archived\)$/ }),
    ).toBeInTheDocument();
    // Held, not disabled: it stays in the tab order and says why (WCAG 2.4.3, 3.3.2).
    expect(accept()).toHaveAttribute("aria-disabled", "true");
    expect(accept()).not.toBeDisabled();
    expect(accept()).toHaveAttribute("aria-describedby", reason.id);
    await user.click(accept());
    expect(sent).toEqual([]);

    // One answer is not enough: the other Ticket still holds it up.
    await user.click(choicesOf(/SES-1-PH02-003/).done);
    expect(screen.getByText(UNDECIDED)).toBeInTheDocument();
    expect(accept()).toHaveAttribute("aria-disabled", "true");
  });

  it("completes the ones called done and leaves the rest, in one acceptance", async () => {
    const { sent, user } = renderDialog(OPEN);
    await screen.findByText(UNDECIDED);
    await user.click(choicesOf(/SES-1-PH02-003/).done);
    await user.click(choicesOf(/SES-1-PH03-001/).notDone);
    expect(screen.getByText("1 done, 1 not done.")).toBeInTheDocument();
    expect(screen.getByText(/marked Not done and never counts as done/)).toBeInTheDocument();
    expect(accept()).not.toHaveAttribute("aria-disabled");
    // A choice can be changed until the acceptance is sent.
    await user.click(choicesOf(/SES-1-PH03-001/).done);
    await user.click(choicesOf(/SES-1-PH03-001/).notDone);
    await user.click(accept());
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({
      accepted: true,
      completed_tickets: ["card-7"],
      accept_unfinished: true,
      unfinished_ids: ["card-8"],
    });
    expect(await screen.findByText("Implementation accepted")).toBeInTheDocument();
  });

  it("answers for every Ticket at once with All done, and with All not done", async () => {
    const { sent, user } = renderDialog(OPEN);
    await user.click(await screen.findByRole("button", { name: "All done" }));
    expect(screen.getByText("2 done, 0 not done.")).toBeInTheDocument();
    expect(choicesOf(/SES-1-PH02-003/).done).toBeChecked();
    expect(choicesOf(/SES-1-PH03-001/).done).toBeChecked();
    await user.click(accept());
    await waitFor(() => expect(sent).toHaveLength(1));
    // Nothing is left, so nothing is accepted without.
    expect(sent[0]).toMatchObject({
      completed_tickets: ["card-7", "card-8"],
      accept_unfinished: false,
    });
    expect(sent[0]).not.toHaveProperty("unfinished_ids");

    await user.click(screen.getByRole("button", { name: "All not done" }));
    expect(screen.getByText("0 done, 2 not done.")).toBeInTheDocument();
    expect(choicesOf(/SES-1-PH03-001/).notDone).toBeChecked();
    await user.click(accept());
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]).toMatchObject({
      accept_unfinished: true,
      unfinished_ids: ["card-7", "card-8"],
    });
    expect(sent[1]).not.toHaveProperty("completed_tickets");
  });

  it("speaks of one Ticket as one, without the buttons for all", async () => {
    renderDialog(OPEN.slice(0, 1));
    expect(
      await screen.findByText(
        "1 delivery Ticket is not completed. Say for each whether it is done.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "All done" })).not.toBeInTheDocument();
  });

  it("asks for nothing when every delivery Ticket is done", async () => {
    const { sent, user } = renderDialog([]);
    // Offered once the readiness has answered, never on a list that has not come.
    await user.click(await screen.findByRole("button", { name: "Accept implementation" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ accept_unfinished: false });
    expect(sent[0]).not.toHaveProperty("completed_tickets");
    expect(screen.queryByRole("radiogroup")).not.toBeInTheDocument();
  });

  it("leaves the choice to a signed-in person", async () => {
    renderDialog(OPEN, { isHuman: false });
    expect(await screen.findByRole("button", { name: "All done" })).toBeDisabled();
    expect(choicesOf(/SES-1-PH02-003/).done).toBeDisabled();
    expect(accept()).toBeDisabled();
  });

  it("shows the Tickets a refusal names when they were not known to be open", async () => {
    const { user } = renderDialog([]);
    await screen.findByRole("button", { name: "Accept implementation" });
    let asked = 0;
    server.use(
      http.get(apiPath(`${LOOP_PATH}/readiness`), () => {
        asked += 1;
        return ok({ ...READINESS, open_delivery: OPEN.slice(0, 1) });
      }),
      http.post(apiPath(`${LOOP_PATH}/completion`), () =>
        failure(409, "ticket_blocked", "Delivery Tickets are still open"),
      ),
    );
    await user.click(accept());
    expect(await screen.findByText("Could not accept")).toBeInTheDocument();
    expect(await screen.findByRole("radiogroup", { name: /SES-1-PH02-003/ })).toBeInTheDocument();
    expect(asked).toBeGreaterThan(0);
  });
});

const FAST: OpenDeliveryTicket[] = [
  {
    id: "card-11",
    ticket_key: "SES-1-UNP-001",
    title: "Fix the typo",
    completed_at: null,
    archived_at: null,
  },
  {
    id: "card-12",
    ticket_key: "SES-1-UNP-002",
    title: "Rename the button",
    completed_at: null,
    archived_at: null,
  },
];

const close = () => screen.getByRole("button", { name: "Close the Loop" });

describe("closing a Loop without a plan", () => {
  it("asks no QA question and names each open Ticket once", async () => {
    renderDialog(FAST, { withoutPlan: true });
    const dialog = await screen.findByRole("dialog", { name: "Close SES-1" });
    expect(dialog).toHaveAccessibleDescription(
      "One decision closes a Loop without a plan. No QA is asked for.",
    );
    expect(await within(dialog).findByText(UNDECIDED)).toBeVisible();
    expect(
      within(dialog).getByRole("radiogroup", { name: "SES-1-UNP-001 Fix the typo" }),
    ).toBeVisible();
    // Every Ticket is the Loop's work, so none is named again as work outside a plan.
    expect(within(dialog).getAllByText("SES-1-UNP-002")).toHaveLength(1);
    expect(within(dialog).queryByText(/outside the plan are still open/)).toBeNull();
    expect(within(dialog).queryByText("Was QA performed?")).toBeNull();
    expect(within(dialog).queryByRole("combobox")).toBeNull();
    expect(within(dialog).queryByRole("heading", { name: /Quality assurance/ })).toBeNull();
    expect(within(dialog).getByRole("button", { name: "All not done" })).toBeVisible();
    expect(
      within(dialog).queryByRole("button", { name: /^Accept (implementation|QA)/ }),
    ).toBeNull();
  });

  it("holds Close the Loop up until each open Ticket has an answer, then sends one decision", async () => {
    const { sent, user } = renderDialog(FAST, { withoutPlan: true });
    const reason = await screen.findByText(UNDECIDED);
    expect(close()).toHaveAttribute("aria-disabled", "true");
    expect(close()).toHaveAttribute("aria-describedby", reason.id);
    await user.click(close());
    expect(sent).toEqual([]);

    await user.click(choicesOf(/SES-1-UNP-001/).done);
    await user.click(choicesOf(/SES-1-UNP-002/).notDone);
    expect(screen.getByText("1 done, 1 not done.")).toBeInTheDocument();
    expect(close()).not.toHaveAttribute("aria-disabled");
    await user.type(screen.getByRole("textbox", { name: "Note (optional)" }), "Small fixes only");
    await user.click(close());
    await waitFor(() => expect(sent).toHaveLength(1));
    // No QA to report on: the dialog sends neither a QA status nor an attestation.
    expect(sent[0]).toEqual({
      version: 1,
      accepted: true,
      note: "Small fixes only",
      completed_tickets: ["card-11"],
      accept_unfinished: true,
      unfinished_ids: ["card-12"],
    });
    expect(await screen.findByText("Loop closed")).toBeInTheDocument();
  });

  it("closes at once when every Ticket is done", async () => {
    const { sent, user } = renderDialog([], { withoutPlan: true });
    await user.click(await screen.findByRole("button", { name: "Close the Loop" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ accepted: true, accept_unfinished: false });
    expect(sent[0]).not.toHaveProperty("completed_tickets");
    expect(screen.queryByRole("radiogroup")).toBeNull();
  });

  it("leaves the decision to a signed-in person", async () => {
    renderDialog(FAST, { withoutPlan: true, isHuman: false });
    expect(await screen.findByRole("button", { name: "All done" })).toBeDisabled();
    expect(choicesOf(/SES-1-UNP-002/).notDone).toBeDisabled();
    expect(close()).toBeDisabled();
    expect(screen.getByText("Only a signed-in person can close a Loop.")).toBeInTheDocument();
  });

  it("says why the server refused", async () => {
    const { user } = renderDialog([], { withoutPlan: true });
    server.use(
      http.post(apiPath(`${LOOP_PATH}/completion`), () =>
        failure(409, "ticket_blocked", "The Loop's Tickets are still open"),
      ),
    );
    await user.click(await screen.findByRole("button", { name: "Close the Loop" }));
    expect(await screen.findByText("Could not close the Loop")).toBeInTheDocument();
    expect(screen.getByText("The Loop's Tickets are still open")).toBeInTheDocument();
  });

  it("keeps the dialog of a Loop with a plan as it is", async () => {
    renderDialog(OPEN);
    expect(await screen.findByRole("dialog", { name: "SES-1 completion and QA" })).toBeVisible();
    expect(await screen.findByText("Was QA performed?")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Close the Loop" })).toBeNull();
  });
});
