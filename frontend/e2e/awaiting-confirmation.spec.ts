import { expect, test, type Locator, type Page } from "playwright/test";
import { approvedAnalysis, approveRoadmap, ticketRow } from "./published-plan";
import { closeDialog, login } from "./support";

/**
 * A Ticket held up only by a person's confirmation of earlier work: it can be worked and
 * completed, and is then done, awaiting confirmation, on its tile and in its rail. Once the person
 * confirms their task, the mark goes away and the Ticket is simply completed.
 */

const TASK = "Sign the mail contract";
const WORK = "Send the confirmation mail";

const FACE = {
  why: "Addresses are only trusted once they are confirmed.",
  if_skipped: "Mail goes to addresses nobody checked.",
  pros: ["The address check moves forward."],
  cons: ["It takes an afternoon."],
};

/** A RoadMap of one Phase: the person's task, and the work that depends on it. */
function roadmap() {
  const task = crypto.randomUUID();
  return {
    kind: "roadmap",
    plan: {
      summary: "Sign the contract, then send the mail.",
      phases: [
        {
          id: crypto.randomUUID(),
          number: 1,
          name: "Mail check",
          objective: "Addresses are confirmed",
          tickets: [
            {
              id: task,
              title: TASK,
              required_actor: "human",
              human_action_reason: "Only the owner may sign a contract.",
              human_instructions: "Sign the contract with the mail provider.",
              summary: "The owner signs the contract with the mail provider.",
              steps: ["Sign the contract.", "Tell the team it is signed."],
              ...FACE,
            },
            {
              id: crypto.randomUUID(),
              title: WORK,
              prerequisite_ticket_ids: [task],
              instructions: "Send the mail and note what changed.",
              acceptance_criteria: ["the mail is sent"],
              summary: "People get a mail that confirms their address.",
              steps: ["Send the mail.", "Tell the team it is sent."],
              ...FACE,
            },
          ],
        },
      ],
    },
  };
}

/** Opens a Ticket over the Kanban from its tile; answers its dialog and the rail's status. */
async function openTicket(
  page: Page,
  title: string,
): Promise<{ dialog: Locator; status: Locator }> {
  await ticketRow(page, title).getByRole("button", { name: title, exact: true }).click();
  const dialog = page.getByRole("dialog", { name: title });
  const status = dialog.getByRole("region", { name: "Status" });
  await expect(status).toBeVisible();
  return { dialog, status };
}

test.describe("done, awaiting confirmation", () => {
  test("a Ticket held up only by a person's task is completed, and the mark goes when the task is confirmed", async ({
    page,
  }) => {
    await login(page);
    const { candidates, headers } = await approvedAnalysis(page, "Awaiting confirmation");
    const plan = await page.request.post(candidates, { headers, data: roadmap() });
    expect(plan.status()).toBe(201);
    await approveRoadmap(page, WORK);

    // The work waits for the person's task only, so it can be started and completed.
    const work = await openTicket(page, WORK);
    await expect(work.status).toContainText(/waits for a person to confirm/);
    await work.dialog.getByRole("button", { name: "Start work" }).click();
    await work.dialog.getByRole("button", { name: "Mark complete" }).click();
    await expect(work.status).toContainText(/Done\s*· awaiting confirmation of/);
    await expect(work.status).not.toContainText("Completed");
    await closeDialog(page);
    await expect(ticketRow(page, WORK)).toContainText("Awaiting confirmation");

    // The person confirms their task.
    const task = await openTicket(page, TASK);
    await task.dialog.getByRole("button", { name: "Confirm human action" }).click();
    await expect(task.status).toContainText("Completed");
    await closeDialog(page);

    // The work is simply completed now: the mark is gone from its tile and its rail.
    await expect(ticketRow(page, WORK)).not.toContainText("Awaiting confirmation");
    const done = await openTicket(page, WORK);
    await expect(done.status).toContainText("Completed");
    await expect(done.status).not.toContainText("awaiting confirmation");
    await closeDialog(page);
  });

  test("an open Ticket says so when the task is confirmed elsewhere, and loses the mark on Reload", async ({
    page,
  }) => {
    test.setTimeout(90_000);
    await login(page);
    const { candidates, headers } = await approvedAnalysis(page, "Confirmed elsewhere");
    const plan = await page.request.post(candidates, { headers, data: roadmap() });
    expect(plan.status()).toBe(201);
    await approveRoadmap(page, WORK);
    const loopPath = candidates.replace(/\/candidates$/, "");
    const cards = await page.request.get(`${loopPath}/cards`);
    const listed = ((await cards.json()) as { data: { id: string; title: string }[] }).data;
    const workId = listed.find((card) => card.title === WORK)?.id ?? "";
    const taskId = listed.find((card) => card.title === TASK)?.id ?? "";

    const work = await openTicket(page, WORK);
    const changed = work.dialog.getByText("This Ticket has changed.");
    await work.dialog.getByRole("button", { name: "Start work" }).click();
    await work.dialog.getByRole("button", { name: "Mark complete" }).click();
    await expect(work.status).toContainText(/Done\s*· awaiting confirmation of/);

    // The person's own changes move the board's marker; the look that follows finds the Ticket on
    // screen as the server holds it, so nothing is said.
    await page.waitForResponse((response) => response.url().includes("/activity?limit=1"));
    await page.waitForResponse(
      (response) =>
        response.request().method() === "GET" &&
        new URL(response.url()).pathname.endsWith(`/cards/${workId}`),
    );
    await expect(changed).toHaveCount(0);

    // The task is confirmed in another tab while the work stays open.
    const task = await page.request.get(`${loopPath}/cards/${taskId}`);
    const version = ((await task.json()) as { data: { version: number } }).data.version;
    const confirmed = await page.request.post(`${loopPath}/cards/${taskId}/confirm`, {
      headers,
      data: { version, note: "" },
    });
    expect(confirmed.status()).toBe(200);

    // The open Ticket keeps what it shows and says that it changed; Reload reads it again.
    await expect(changed).toBeVisible({ timeout: 15_000 });
    await expect(work.status).toContainText(/awaiting confirmation of/);
    await work.dialog.getByRole("button", { name: "Reload" }).click();
    await expect(work.status).toContainText("Completed");
    await expect(work.status).not.toContainText("awaiting confirmation");
    await expect(changed).toHaveCount(0);
    await closeDialog(page);
    await expect(ticketRow(page, WORK)).not.toContainText("Awaiting confirmation");
  });
});
