import { expect, test } from "playwright/test";
import { mcpCall } from "./mcp";
import {
  boardIdFromUrl,
  boardWithLoop,
  closeDialog,
  issueToken,
  login,
  loopIdFromUrl,
  uniqueName,
} from "./support";

const ALL_WORK_SCOPES = [
  "boards:read",
  "loops:read",
  "loops:write",
  "cards:read",
  "cards:write",
  "comments:write",
  "discussions:read",
  "discussions:write",
];

test.describe("AI026: visible dates, edit/delete discussions, and For you / For AI views", () => {
  test("shows Created/Last modified dates, dual For you/For AI views across surfaces, and edits/deletes a discussion", async ({
    page,
  }) => {
    await login(page);
    const loopName = uniqueName("Dual views loop");
    await boardWithLoop(page, uniqueName("Dual views board"), loopName);
    const boardId = boardIdFromUrl(page);
    const loopId = loopIdFromUrl(page);
    const token = await issueToken(page, ALL_WORK_SCOPES);

    // 1. Visible Created / Last modified on Loop header and Board Loop list.
    await expect(page.getByText(/Created .+ · Last modified /)).toBeVisible();

    // 2. Create a fast-track Ticket, add a dual AI comment and a dual Loop note via MCP.
    const ticketTitle = uniqueName("Split API handler");
    const createdTicket = await mcpCall(page, token, "create_ticket", {
      board_id: boardId,
      loop_id: loopId,
      title: ticketTitle,
      description: "Break up the large endpoint module.",
    });
    const cardId = String((createdTicket.ticket as { id: string }).id);

    await mcpCall(page, token, "comment_ticket", {
      board_id: boardId,
      card_id: cardId,
      for_ai: "Updated `backend/app/api/v1/routes.py` with helper `split_handler`.",
      for_you: "Split the server endpoint into smaller parts for easier maintenance.",
    });

    await mcpCall(page, token, "write_note", {
      board_id: boardId,
      loop_id: loopId,
      for_ai: "Baseline commit `deadbeef` verified with `pytest -q`.",
      for_you: "Recorded the clean starting point after all checks passed.",
    });

    // Reload Loop page: verify Created/Last modified on Ticket card, Ticket facts, dual comments and dual Loop notes.
    await page.reload();
    const ticketCard = page.getByRole("listitem").filter({ hasText: ticketTitle }).first();
    await expect(ticketCard).toContainText(/Created /);
    await expect(ticketCard).toContainText(/Last modified /);

    await ticketCard.getByRole("button", { name: ticketTitle, exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText("Created", { exact: true })).toBeVisible();
    await expect(dialog.getByText("Last modified", { exact: true })).toBeVisible();
    await expect(
      dialog.getByText("Split the server endpoint into smaller parts for easier maintenance."),
    ).toBeVisible();
    await expect(dialog.getByText(/split_handler/)).toHaveCount(0);

    await dialog
      .getByRole("tablist", { name: "Comment view" })
      .getByRole("tab", { name: "For AI" })
      .click();
    await expect(dialog.getByText(/split_handler/)).toBeVisible();
    await closeDialog(page);

    // Loop Notes panel shows For you by default and switches to For AI.
    await page.getByRole("tab", { name: "Notes" }).click();
    await expect(
      page.getByText("Recorded the clean starting point after all checks passed."),
    ).toBeVisible();
    await expect(page.getByText(/deadbeef/)).toHaveCount(0);
    await page
      .getByRole("tablist", { name: "Notes view" })
      .getByRole("tab", { name: "For AI" })
      .click();
    await expect(page.getByText(/deadbeef/)).toBeVisible();

    // 3. Open a board discussion via MCP with dual for_ai / for_you, verify views, dates, edit and delete.
    const discTitle = uniqueName("Migration plan");
    const opened = await mcpCall(page, token, "open_discussion", {
      board_id: boardId,
      title: discTitle,
      for_ai: "Run `alembic upgrade head` against `board.sqlite` before deploy.",
      for_you: "We should update the database structure before releasing the new version.",
    });
    const discussionId = String(opened.discussion_id);

    await page.goto(`/boards/${boardId}/discussions/${discussionId}`);
    await expect(page.getByRole("heading", { name: discTitle, level: 1 })).toBeVisible();
    await expect(
      page.getByText("We should update the database structure before releasing the new version."),
    ).toBeVisible();
    await expect(page.getByRole("tabpanel", { name: "For you" })).not.toContainText("board.sqlite");
    await expect(page.getByRole("group", { name: "Facts" })).toContainText("Started");
    await expect(page.getByRole("group", { name: "Facts" })).toContainText("Last modified");

    await page.getByRole("tablist", { name: "View" }).getByRole("tab", { name: "For AI" }).click();
    await expect(page.getByRole("tabpanel", { name: "For AI" })).toContainText("board.sqlite");

    // Edit the discussion thread as the signed-in human (controls sit under the "More" expander).
    const updatedTitle = `${discTitle} (updated)`;
    await page.getByText("More", { exact: true }).click();
    await page.getByRole("button", { name: "Edit discussion" }).click();
    const editDialog = page.getByRole("dialog", { name: "Edit discussion" });
    await editDialog.getByLabel("Title").fill(updatedTitle);
    await editDialog.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByRole("heading", { name: updatedTitle, level: 1 })).toBeVisible();

    // Delete the discussion thread with confirmation dialog and verify it is gone.
    await page.getByRole("button", { name: "Delete discussion" }).click();
    const confirm = page.getByRole("dialog", { name: "Delete this discussion?" });
    await confirm.getByRole("button", { name: "Delete discussion" }).click();
    await expect(page).toHaveURL(new RegExp(`/boards/${boardId}$`));
    await expect(page.getByText(updatedTitle)).toHaveCount(0);
  });
});
