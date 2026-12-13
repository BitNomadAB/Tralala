import { expect, test, type Page } from "playwright/test";
import { roadmap, ticketRow } from "./published-plan";
import {
  addCard,
  boardIdFromUrl,
  closeDialog,
  createBoard,
  createLoop,
  csrfToken,
  login,
  openPlanDocument,
  showTab,
  uniqueName,
} from "./support";

const POC_DECISION = {
  kind: "decision",
  title: "Use a gentle banner colour",
  chosen: "The banner uses a calm tint.",
  reason: "It fits the surrounding layout.",
  alternative: "A bright accent tint.",
  change_path: "Adjust the theme token later.",
  builds_on: "The welcome header matches this tint.",
};

const POC_MISSING = {
  kind: "missing",
  title: "Support mailbox address",
  missing: "An email address for customer replies.",
  reason: "Outbound notes need a reply address.",
  chosen: "Replies are held in the draft queue for now.",
  change_path: "Add the mailbox address in settings.",
};

async function createFasttrackBoard(page: Page, name: string): Promise<string> {
  await page.getByRole("button", { name: "New board" }).click();
  const dialog = page.getByRole("dialog", { name: "New board" });
  await dialog.getByLabel("Name").fill(name);
  await dialog.getByRole("radio", { name: /Fasttrack/ }).check();
  await dialog.getByRole("button", { name: "Create board" }).click();
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
  await expect(page.getByText("Fasttrack", { exact: true })).toBeVisible();
  return boardIdFromUrl(page);
}

async function submitAnalysis(
  page: Page,
  loopBase: string,
  headers: Record<string, string>,
): Promise<void> {
  const response = await page.request.post(`${loopBase}/candidates`, {
    headers,
    data: {
      kind: "analysis",
      analysis: {
        outcome: "Ship the copy update cleanly",
        findings: [
          {
            id: "F-01",
            title: "Shared banner component exists",
            category: "reuse",
            technical_detail: "Existing layout header handles notices.",
            plain_language: "The existing notice bar can be updated directly.",
          },
        ],
        recommendation: "Update the copy and verify in the browser.",
      },
    },
  });
  expect(response.status(), await response.text()).toBe(201);
}

async function recordPoc(
  page: Page,
  loopBase: string,
  headers: Record<string, string>,
  body: Record<string, unknown>,
): Promise<void> {
  const response = await page.request.post(`${loopBase}/poc-decisions`, { headers, data: body });
  expect(response.status(), await response.text()).toBe(201);
}

async function completeTicket(page: Page, title: string): Promise<void> {
  await ticketRow(page, title).getByRole("button", { name: title, exact: true }).click();
  const dialog = page.getByRole("dialog", { name: title });
  await dialog.getByRole("button", { name: "Start work" }).click();
  await dialog.getByRole("button", { name: "Mark complete" }).click();
  await expect(dialog.getByRole("region", { name: "Status" })).toContainText("Completed");
  await closeDialog(page);
}

async function createCompletedUnplannedLoop(
  page: Page,
  boardId: string,
  loopName: string,
  ticketTitle: string,
): Promise<void> {
  await page.goto(`/boards/${boardId}`);
  await createLoop(page, loopName);
  await addCard(page, "Backlog", ticketTitle);
  await completeTicket(page, ticketTitle);
}

test.describe("fasttrack governance and strict compatibility", () => {
  test("auto-publishes RoadMap after analysis approval, keeps POC log quiet, and closes in one click", async ({
    page,
  }) => {
    await login(page);
    const boardName = uniqueName("Fasttrack flow");
    const boardId = await createFasttrackBoard(page, boardName);
    const loopName = "Copy refresh";
    const loopId = await createLoop(page, loopName);
    const loopBase = `/api/v1/boards/${boardId}/loops/${loopId}`;
    const headers = { "X-CSRF-Token": await csrfToken(page) };

    const info = await openPlanDocument(page, "Info");
    await info.getByLabel("Write or revise Info").fill("Refresh the onboarding banner wording.");
    await info.getByRole("button", { name: "Save as new revision" }).click();
    await expect(info.getByText(/revision 1/)).toBeVisible();

    await submitAnalysis(page, loopBase, headers);
    await page.reload();
    const analysis = await openPlanDocument(page, "Analysis");
    await analysis.getByRole("button", { name: "Approve analysis" }).click();
    await expect(analysis.getByRole("button", { name: "Approved" })).toBeVisible();

    // Submitting a validated RoadMap on an analysis-gate Fasttrack Loop auto-publishes Tickets.
    const plan = await page.request.post(`${loopBase}/candidates`, {
      headers,
      data: roadmap(["Ship banner copy"]),
    });
    expect(plan.status(), await plan.text()).toBe(201);

    await showTab(page, "Kanban");
    await page.reload();
    await expect(ticketRow(page, "Ship banner copy")).toBeVisible();

    await recordPoc(page, loopBase, headers, POC_DECISION);
    await recordPoc(page, loopBase, headers, POC_MISSING);
    await completeTicket(page, "Ship banner copy");

    // Dashboard suppresses routine POC noise on Fasttrack while still surfacing missing items.
    await page.goto("/");
    const pocRow = page
      .getByRole("list", { name: "Waits for you" })
      .getByRole("listitem")
      .filter({ hasText: boardName })
      .filter({ hasText: "Review decisions" });
    await expect(pocRow).toContainText("1 thing is missing from a person.");
    await expect(pocRow).not.toContainText("POC decision");

    // One-click Fasttrack close bulk-approves open POC decisions while keeping missing items open.
    await page.goto(`/boards/${boardId}/loops/${loopId}`);
    await page.getByRole("button", { name: /^(Accept work|Finalize Loop)$/ }).click();
    const dialog = page.getByRole("dialog", { name: /^Close / });
    await expect(dialog.getByLabel("QA status")).toHaveCount(0);
    const pocBox = dialog.getByRole("checkbox", { name: /Approve open POC decisions \(1\)/ });
    await expect(pocBox).toBeChecked();
    await expect(dialog.getByText(/1 missing-from-person item stays open/)).toBeVisible();
    await dialog.getByRole("button", { name: "Close Loop (verified)" }).click();
    await expect(page.getByRole("dialog")).toContainText("is completed");
    await closeDialog(page);

    const pocListResponse = await page.request.get(`${loopBase}/poc-decisions`);
    const pocItems = (await pocListResponse.json()).data.items as {
      kind: string;
      status: string;
    }[];
    expect(pocItems.find((item) => item.kind === "decision")?.status).toBe("ok");
    expect(pocItems.find((item) => item.kind === "missing")?.status).toBe("open");

    await page.goto(`/boards/${boardId}/history`);
    const record = page.getByRole("listitem").filter({ hasText: loopName });
    await expect(record).toContainText("QA fasttrack_verified");
  });

  test("switches a board to Fasttrack, handles Ready to verify fix Tickets, and bulk-closes Loops", async ({
    page,
  }) => {
    await login(page);
    const boardName = uniqueName("Switch to fasttrack");
    await createBoard(page, boardName);
    const boardId = boardIdFromUrl(page);
    await expect(page.getByText("Fasttrack", { exact: true })).toHaveCount(0);

    await page.getByRole("button", { name: "Board actions" }).click();
    await page.getByRole("menuitem", { name: "Edit board" }).click();
    const edit = page.getByRole("dialog", { name: "Edit board" });
    await edit.getByRole("radio", { name: /Fasttrack/ }).check();
    await edit.getByRole("button", { name: "Save board" }).click();
    await expect(page.getByText("Fasttrack", { exact: true })).toBeVisible();

    await createCompletedUnplannedLoop(page, boardId, "Quick verify", "Update notice");
    await createCompletedUnplannedLoop(page, boardId, "Batch alpha", "Tidy spacing");
    await createCompletedUnplannedLoop(page, boardId, "Batch beta", "Check footer");

    await page.goto(`/boards/${boardId}`);
    const readySection = page.getByRole("region", { name: /^Ready to verify/ });
    const readyList = readySection.getByRole("list", { name: "Ready to verify" });
    const quickRow = readyList.getByRole("listitem").filter({ hasText: "Quick verify" });
    await expect(quickRow).toBeVisible();

    // Creating a fix Ticket drops the Loop from Ready to verify until the fix is completed.
    await quickRow.getByRole("button", { name: "Create fix Ticket" }).click();
    await quickRow.getByPlaceholder("What needs to be fixed?").fill("Adjust contrast");
    await quickRow.getByRole("button", { name: "Add fix Ticket" }).click();
    await expect(quickRow).toHaveCount(0);

    await page.getByRole("link", { name: "Quick verify", exact: true }).click();
    await completeTicket(page, "Adjust contrast");

    await page.goto(`/boards/${boardId}`);
    const returnedRow = readyList.getByRole("listitem").filter({ hasText: "Quick verify" });
    await returnedRow.getByRole("button", { name: "Looks good -> Close" }).click();
    await expect(returnedRow).toHaveCount(0);

    // Bulk-close the remaining two ready Loops in one sweep.
    await readyList.getByRole("checkbox", { name: "Select Batch alpha for bulk close" }).check();
    await readyList.getByRole("checkbox", { name: "Select Batch beta for bulk close" }).check();
    await readySection.getByRole("button", { name: "Close selected (2)" }).click();

    const bulk = page.getByRole("dialog", { name: "Close 2 Loops" });
    await bulk.getByRole("button", { name: "Close 2 Loops" }).click();
    await expect(bulk.getByText("Closed 2 of 2.")).toBeVisible();
    await bulk.getByRole("button", { name: "Done" }).click();

    await expect(readyList).toHaveCount(0);
    await expect(page.getByText("Completed (3)", { exact: true })).toBeVisible();
  });

  test("keeps Strict board governance unchanged without auto-publish or quick close", async ({
    page,
  }) => {
    await login(page);
    const boardName = uniqueName("Strict guard");
    await createBoard(page, boardName);
    const boardId = boardIdFromUrl(page);
    await expect(page.getByText("Fasttrack", { exact: true })).toHaveCount(0);

    const loopId = await createLoop(page, "Strict delivery");
    const loopBase = `/api/v1/boards/${boardId}/loops/${loopId}`;
    const headers = { "X-CSRF-Token": await csrfToken(page) };

    const info = await openPlanDocument(page, "Info");
    await info.getByLabel("Write or revise Info").fill("Keep explicit RoadMap and QA gates.");
    await info.getByRole("button", { name: "Save as new revision" }).click();
    await expect(info.getByText(/revision 1/)).toBeVisible();

    await submitAnalysis(page, loopBase, headers);
    await page.reload();
    const analysis = await openPlanDocument(page, "Analysis");
    await analysis.getByRole("button", { name: "Approve analysis" }).click();
    await expect(analysis.getByRole("button", { name: "Approved" })).toBeVisible();

    const plan = await page.request.post(`${loopBase}/candidates`, {
      headers,
      data: roadmap(["Strict ticket"]),
    });
    expect(plan.status(), await plan.text()).toBe(201);

    // Strict board does not auto-publish Tickets until RoadMap is explicitly approved.
    await showTab(page, "Kanban");
    await page.reload();
    await expect(ticketRow(page, "Strict ticket")).toHaveCount(0);

    const roadmapDoc = await openPlanDocument(page, "RoadMap");
    await roadmapDoc.getByRole("button", { name: /^Approve RoadMap/ }).click();
    await expect(roadmapDoc.getByRole("button", { name: "Approved" })).toBeVisible();
    await showTab(page, "Kanban");
    await page.reload();
    await expect(ticketRow(page, "Strict ticket")).toBeVisible();

    await recordPoc(page, loopBase, headers, POC_DECISION);
    await completeTicket(page, "Strict ticket");
    await expect(page.getByRole("region", { name: "Column Done" })).toContainText("Strict ticket");

    // Routine POC decisions still call for review on Strict boards.
    await page.goto("/");
    const strictPocRow = page
      .getByRole("list", { name: "Waits for you" })
      .getByRole("listitem")
      .filter({ hasText: boardName })
      .filter({ hasText: "Review decisions" });
    await expect(strictPocRow).toContainText("1 POC decision waits for your review.");

    // Strict board page does not offer Ready to verify for planned Loops.
    await page.goto(`/boards/${boardId}`);
    await expect(page.getByRole("list", { name: "Ready to verify" })).toHaveCount(0);

    // Completion dialog still asks for explicit QA status rather than Fasttrack quick close.
    await page.goto(`/boards/${boardId}/loops/${loopId}`);
    await page.getByRole("button", { name: /^(Accept work|Finalize Loop)$/ }).click();
    const completion = page.getByRole("dialog", { name: /completion and QA/ });
    await expect(completion.getByLabel("QA status")).toBeVisible();
    await expect(completion.getByRole("button", { name: "Close Loop (verified)" })).toHaveCount(0);
    await completion.getByRole("button", { name: "Accept implementation" }).click();
    await expect(completion.getByRole("button", { name: "Accept QA and complete" })).toBeDisabled();
    await closeDialog(page);
    await expect(page.getByText(/1\/1 Tickets done/)).toBeVisible();
    await page
      .getByRole("region", { name: "Column Review" })
      .getByRole("button", { name: /^QA —/ })
      .click();
    await expect(page.getByRole("button", { name: "Confirm human action" })).toHaveCount(0);
    await page.getByRole("link", { name: "Review QA" }).click();
    await expect(completion.getByLabel("QA status")).toBeVisible();
    await page.goto("/boards/" + boardId);
    const queue = page.getByRole("region", { name: "Awaiting QA" });
    await expect(queue).toContainText("Strict delivery");
    await page.getByRole("button", { name: "Board actions" }).click();
    await page.getByRole("menuitem", { name: "Edit board" }).click();
    const edit = page.getByRole("dialog", { name: "Edit board" });
    await edit.getByRole("radio", { name: /Fasttrack/ }).check();
    await edit.getByRole("button", { name: "Save board" }).click();
    await expect(edit).toHaveCount(0);
    await queue.getByRole("link", { name: /Review QA/ }).click();
    const review = page.getByRole("dialog");
    await expect(review.getByRole("button", { name: "Start formal QA" })).toHaveCount(0);
    await review.getByRole("button", { name: "Close Loop (verified)" }).click();
    await expect(review).toContainText("is completed");
  });
});
