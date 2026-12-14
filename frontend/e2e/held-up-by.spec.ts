import { expect, test, type Locator } from "playwright/test";
import {
  approvedAnalysis,
  approveRoadmap,
  roadmapWithPrerequisites,
  ticketRow,
} from "./published-plan";
import { closeDialog, login } from "./support";

const WORDING = "Approve the wording";
const MAIL = "Write the mail";
const LINK = "Send the link";

/** The key of the Ticket `title` names in the list, read from its link ("<key> <title>"). */
async function keyOf(list: Locator, title: string): Promise<string> {
  const link = list.getByRole("link", { name: new RegExp(`${title}$`) });
  const text = (await link.textContent()) ?? "";
  const key = text.replace(title, "").trim();
  expect(key).not.toBe("");
  return key;
}

test.describe("what holds a Ticket up", () => {
  test("frees a blocked Ticket from its own view, one row of Held up by at a time", async ({
    page,
  }) => {
    await login(page);
    const { candidates, headers } = await approvedAnalysis(page, "Held up journey");
    const plan = await page.request.post(candidates, {
      headers,
      data: roadmapWithPrerequisites(WORDING, MAIL, LINK),
    });
    expect(plan.status()).toBe(201);
    await approveRoadmap(page, LINK);

    // The Ticket waits for the two before it, and its own view says by what.
    await ticketRow(page, LINK).getByRole("button", { name: LINK, exact: true }).click();
    const ticket = page.getByRole("dialog", { name: LINK });
    const status = ticket.getByRole("region", { name: "Status" });
    await expect(status).toContainText("Blocked");
    const heldUpBy = ticket.getByRole("list", { name: "Held up by" });
    await expect(heldUpBy.getByRole("listitem")).toHaveCount(2);
    const wordingKey = await keyOf(heldUpBy, WORDING);
    const mailKey = await keyOf(heldUpBy, MAIL);
    await expect(heldUpBy.getByRole("listitem").filter({ hasText: WORDING })).toContainText(
      "Only a person can do this work.",
    );

    // Each row's button names the other Ticket, in other words than this Ticket's own buttons.
    await expect(ticket.getByRole("button", { name: "Confirm human action" })).toHaveCount(0);
    await heldUpBy.getByRole("button", { name: `Confirm ${wordingKey}` }).click();
    await expect(heldUpBy.getByRole("listitem")).toHaveCount(1);
    await expect(heldUpBy.getByRole("button", { name: `Confirm ${wordingKey}` })).toHaveCount(0);
    await heldUpBy.getByRole("button", { name: `Complete ${mailKey}` }).click();

    // Nothing holds it up any more: the list is gone and the Ticket is ready, without leaving it.
    await expect(ticket.getByRole("list", { name: "Held up by" })).toHaveCount(0);
    await expect(status).toContainText("Ready");
    await expect(ticket.getByRole("button", { name: "Start work" })).toBeVisible();
    await closeDialog(page);

    // The two Tickets before it were done from there.
    for (const title of [WORDING, MAIL]) {
      await expect(ticketRow(page, title)).toContainText("done");
      await expect(ticketRow(page, title)).not.toContainText("Not done");
    }
  });
});
