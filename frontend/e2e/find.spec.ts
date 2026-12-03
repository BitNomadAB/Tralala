import { expect, test, type Locator, type Page } from "playwright/test";
import {
  addCard,
  boardIdFromUrl,
  boardWithLoop,
  cardTile,
  closeDialog,
  createBoard,
  login,
  openCard,
  settingsLink,
  uniqueName,
} from "./support";

/** The header's search field, on every page. */
function findField(page: Page): Locator {
  return page.getByRole("combobox", { name: "Search all boards", exact: true });
}

/** One group of the open list, by its heading. */
function findGroup(page: Page, heading: string): Locator {
  return page
    .getByRole("listbox", { name: "Search results" })
    .getByRole("group", { name: heading, exact: true });
}

/**
 * A Loop name whose two first characters, the Loop key's prefix, no other journey uses, so the
 * Ticket key this journey searches for exists on its own board only.
 */
function rareLoopName(): string {
  const letter = "ABCDEFGHJKLMNPQRSTUVWXYZ".charAt(Math.floor(Math.random() * 24));
  return `9${letter} Search journey`;
}

test.describe("the search in the header", () => {
  test("a Ticket key typed on another page finds the Ticket, the discussion that points at it and the Ticket that mentions it, and Enter opens it", async ({
    page,
  }) => {
    test.setTimeout(90_000);
    await login(page);
    const boardName = uniqueName("Search board");
    const { boardId, loopId } = await boardWithLoop(page, boardName, rareLoopName());
    const loop = await page.request.get(`/api/v1/boards/${boardId}/loops/${loopId}`);
    const loopKey = ((await loop.json()).data as { key: string }).key;
    const target = "Ship the export button";
    const other = "Announce the export";
    const targetKey = `${loopKey}-UNP-001`;
    const otherKey = `${loopKey}-UNP-002`;
    const threadTitle = uniqueName("Export timing");

    await test.step("a Loop with two Tickets, the second mentioning the first in a comment", async () => {
      await addCard(page, "Todo", target);
      await expect(cardTile(page, "Todo", target)).toContainText(targetKey);
      await addCard(page, "Todo", other);
      await expect(cardTile(page, "Todo", other)).toContainText(otherKey);
      const ticket = await openCard(page, "Todo", other);
      const comment = `Waits until ${targetKey} is shipped.`;
      await ticket.getByLabel("New comment").fill(comment);
      await ticket.getByRole("button", { name: "Send comment" }).click();
      await expect(ticket.getByText(comment)).toBeVisible();
      await closeDialog(page);
    });

    await test.step("a discussion on the board points at the first Ticket", async () => {
      await page.goto(`/boards/${boardId}`);
      await expect(page.getByRole("heading", { name: boardName, level: 1 })).toBeVisible();
      await page
        .getByRole("region", { name: "Discussions", exact: true })
        .getByRole("button", { name: "New discussion" })
        .click();
      const dialog = page.getByRole("dialog", { name: "New discussion" });
      await dialog.getByRole("textbox", { name: "Title" }).fill(threadTitle);
      await dialog.getByRole("textbox", { name: "Question" }).fill("When does the export ship?");
      await dialog.getByRole("button", { name: "Start discussion" }).click();
      await expect(page.getByRole("heading", { name: threadTitle, level: 1 })).toBeVisible();
      const form = page.getByRole("form", { name: "Your reply" });
      const answer = "This Ticket decides it.";
      await form.getByRole("textbox", { name: "Reply" }).fill(answer);
      await form.getByRole("textbox", { name: "About Ticket" }).fill(targetKey);
      await form.getByRole("button", { name: "Send", exact: true }).click();
      await expect(page.getByRole("list", { name: "Comments" }).getByText(answer)).toBeVisible();
    });

    await test.step("Ctrl+E on Settings moves the focus to the field, and the key finds three groups", async () => {
      await settingsLink(page).click();
      await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
      await page.keyboard.press("Control+e");
      await expect(findField(page)).toBeFocused();
      await page.keyboard.type(targetKey);

      const direct = findGroup(page, "Go to").getByRole("option");
      await expect(direct).toHaveCount(1);
      await expect(direct).toContainText(targetKey);
      await expect(direct).toContainText(target);
      await expect(direct).toContainText(boardName);

      const threads = findGroup(page, "Mentioned in discussions").getByRole("option");
      await expect(threads).toHaveCount(1);
      await expect(threads).toContainText(threadTitle);
      await expect(threads).toContainText("Refers to the Ticket");

      const tickets = findGroup(page, "Mentioned in other Tickets").getByRole("option");
      await expect(tickets).toHaveCount(1);
      await expect(tickets).toContainText(otherKey);
      await expect(tickets).toContainText(other);
      await expect(tickets).toContainText("In a comment");

      // The first row is highlighted, and the field says so to a screen reader.
      await expect(direct).toHaveAttribute("aria-selected", "true");
      await expect(findField(page)).toHaveAttribute(
        "aria-activedescendant",
        (await direct.getAttribute("id")) ?? "",
      );
    });

    await test.step("Enter opens the Ticket's page and closes the list", async () => {
      await page.keyboard.press("Enter");
      await expect(page).toHaveURL(
        new RegExp(`/boards/${boardId}/loops/${loopId}/tickets/[0-9a-f-]{36}$`),
      );
      await expect(page.getByRole("heading", { name: target, exact: true })).toBeVisible();
      await expect(
        page.getByRole("navigation", { name: "Breadcrumb" }).locator('[aria-current="page"]'),
      ).toHaveText(targetKey);
      await expect(page.getByRole("listbox", { name: "Search results" })).toHaveCount(0);
      await expect(findField(page)).toHaveValue("");
    });
  });

  test("a board's name typed on another page lists the board under Boards, and choosing it opens the board", async ({
    page,
  }) => {
    await login(page);
    const boardName = uniqueName("Findable board");
    await createBoard(page, boardName);
    const boardId = boardIdFromUrl(page);

    await settingsLink(page).click();
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
    await findField(page).fill(boardName);

    const boards = findGroup(page, "Boards").getByRole("option");
    await expect(boards).toHaveCount(1);
    await expect(boards).toContainText(boardName);

    await boards.click();
    await expect(page).toHaveURL(new RegExp(`/boards/${boardId}$`));
    await expect(page.getByRole("heading", { name: boardName, level: 1 })).toBeVisible();
    await expect(page.getByRole("listbox", { name: "Search results" })).toHaveCount(0);
    await expect(findField(page)).toHaveValue("");
  });
});
