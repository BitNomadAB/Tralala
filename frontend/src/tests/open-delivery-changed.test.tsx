import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { LoopCompletionDialog } from "@/features/loops/LoopCompletionDialog";
import type { OpenDeliveryTicket } from "@/lib/types";
import { isRecord } from "./msw/cards";
import { apiPath, failure, ok } from "./msw/envelope";
import { BOARD_ID, closingDialogReads, LOOP, LOOP_PATH } from "./msw/loops";
import { server } from "./msw/server";
import { READINESS } from "./msw/ticketView";

function open(id: string, key: string, title: string): OpenDeliveryTicket {
  return { id, ticket_key: key, title, completed_at: null, archived_at: null };
}

const SEEN = [open("card-7", "SES-1-PH02-003", "Switch payments off")];
const NOW_OPEN = [...SEEN, open("card-9", "SES-1-PH02-004", "Turn the old export off")];

/**
 * The dialog over a Loop whose readiness lists `SEEN` until the server refuses an acceptance with
 * `409 unfinished_changed`, and `NOW_OPEN` from then on, as another person reopened a Ticket in
 * between. Every acceptance sent is kept, and only the second one is taken.
 */
function renderDialog({ withoutPlan = false } = {}) {
  let listed = SEEN;
  const sent: Record<string, unknown>[] = [];
  server.use(
    http.get(apiPath(`${LOOP_PATH}/readiness`), () => ok({ ...READINESS, open_delivery: listed })),
    http.post(apiPath(`${LOOP_PATH}/completion`), async ({ request }) => {
      const body: unknown = await request.json();
      if (isRecord(body)) sent.push(body);
      if (sent.length > 1) return ok({});
      listed = NOW_OPEN;
      return failure(
        409,
        "unfinished_changed",
        "The Tickets that are not done have changed since you saw them",
        { open: NOW_OPEN },
      );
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
          isHuman
          onClose={() => undefined}
          onChanged={() => undefined}
        />
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { sent, user: userEvent.setup() };
}

/** The choice `name` of the open Ticket whose key matches `key`. */
function radio(key: RegExp, name: "Done" | "Not done") {
  return within(screen.getByRole("radiogroup", { name: key })).getByRole("radio", { name });
}

const NEW_LIST = "2 delivery Tickets are not completed. Say for each whether it is done.";

describe("saying which Tickets are done, when they changed meanwhile", () => {
  it("shows the new list after the refusal and asks the person again", async () => {
    const { sent, user } = renderDialog();
    const accept = () => screen.getByRole("button", { name: "Accept implementation" });
    await screen.findByRole("radiogroup", { name: /SES-1-PH02-003/ });
    await user.click(radio(/SES-1-PH02-003/, "Not done"));
    await user.click(accept());

    expect(await screen.findByText("Could not accept")).toBeInTheDocument();
    expect(
      screen.getByText("The Tickets that are not done have changed since you saw them"),
    ).toBeInTheDocument();
    // The new list is shown, and the choice made for the old one no longer holds.
    expect(await screen.findByText(NEW_LIST)).toBeInTheDocument();
    expect(
      screen.getByRole("radiogroup", { name: "SES-1-PH02-004 Turn the old export off" }),
    ).toBeInTheDocument();
    expect(radio(/SES-1-PH02-003/, "Not done")).not.toBeChecked();
    expect(accept()).toHaveAttribute("aria-disabled", "true");
    expect(sent[0]).toMatchObject({ accept_unfinished: true, unfinished_ids: ["card-7"] });

    await user.click(radio(/SES-1-PH02-003/, "Not done"));
    await user.click(radio(/SES-1-PH02-004/, "Done"));
    await user.click(accept());
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]).toMatchObject({
      completed_tickets: ["card-9"],
      accept_unfinished: true,
      unfinished_ids: ["card-7"],
    });
    expect(await screen.findByText("Implementation accepted")).toBeInTheDocument();
  });

  it("does the same when closing a Loop without a plan", async () => {
    const { sent, user } = renderDialog({ withoutPlan: true });
    const close = () => screen.getByRole("button", { name: "Close the Loop" });
    await screen.findByRole("radiogroup", { name: /SES-1-PH02-003/ });
    await user.click(radio(/SES-1-PH02-003/, "Done"));
    await user.click(close());

    expect(await screen.findByText("Could not close the Loop")).toBeInTheDocument();
    expect(await screen.findByText(NEW_LIST)).toBeInTheDocument();
    expect(sent[0]).toMatchObject({ completed_tickets: ["card-7"], accept_unfinished: false });
    expect(close()).toHaveAttribute("aria-disabled", "true");
    expect(sent).toHaveLength(1);
  });
});
