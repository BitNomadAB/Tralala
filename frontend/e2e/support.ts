import { expect, type Locator, type Page } from "playwright/test";

export const ADMIN = {
  username: process.env.E2E_ADMIN_USERNAME ?? "admin",
  password: process.env.E2E_ADMIN_PASSWORD ?? "e2e-password",
};

export function uniqueName(prefix: string): string {
  return `${prefix} ${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
}

export async function login(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Username").fill(ADMIN.username);
  await page.getByLabel("Password").fill(ADMIN.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Boards", level: 1 })).toBeVisible();
}

/** The app header's Settings link, not a "Settings" link inside the page itself. */
export function settingsLink(page: Page): Locator {
  return page.getByRole("banner").getByRole("link", { name: "Settings", exact: true });
}

export async function createBoard(page: Page, name: string): Promise<void> {
  await page.getByRole("button", { name: "New board" }).click();
  const dialog = page.getByRole("dialog", { name: "New board" });
  await dialog.getByLabel("Name").fill(name);
  await dialog.getByRole("button", { name: "Create board" }).click();
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
}

export async function createLoop(page: Page, name: string): Promise<string> {
  await page.getByRole("button", { name: "New Loop" }).click();
  const dialog = page.getByRole("dialog", { name: "New Loop" });
  await dialog.getByLabel("Name").fill(name);
  await dialog.getByRole("button", { name: "Create Loop" }).click();
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
  await expect(page.getByRole("region", { name: /^Column / }).first()).toBeVisible();
  return loopIdFromUrl(page);
}

export async function boardWithLoop(
  page: Page,
  boardName: string,
  loopName = "Delivery",
): Promise<{ boardId: string; loopId: string }> {
  await createBoard(page, boardName);
  const boardId = boardIdFromUrl(page);
  const loopId = await createLoop(page, loopName);
  return { boardId, loopId };
}

export function listRegion(page: Page, listName: string): Locator {
  return page.getByRole("region", { name: `Column ${listName}` });
}

export function cardTile(page: Page, listName: string, title: string): Locator {
  return listRegion(page, listName).getByRole("listitem").filter({ hasText: title });
}

export async function addCard(page: Page, listName: string, title: string): Promise<void> {
  const list = listRegion(page, listName);
  await list.getByRole("button", { name: "Add card" }).click();
  await list.getByLabel(`New card in ${listName}`).fill(title);
  await list.getByRole("button", { name: "Add card" }).click();
  await expect(cardTile(page, listName, title)).toBeVisible();
}

/** Shows one of the Loop page's tabs; the tab is in the URL, so a reload stays on it. */
export async function showTab(page: Page, name: "Kanban" | "Plan" | "Notes"): Promise<Locator> {
  await page.getByRole("tab", { name, exact: true }).click();
  const panel = page.getByRole("tabpanel", { name });
  await expect(panel).toBeVisible();
  return panel;
}

/** Opens one of the Loop's planning documents on the Plan tab; returns the documents section. */
export async function openPlanDocument(
  page: Page,
  name: "Info" | "Analysis" | "RoadMap",
): Promise<Locator> {
  const plan = await showTab(page, "Plan");
  const documents = plan.getByRole("region", { name: "Planning documents" });
  await documents.getByRole("button", { name, exact: true }).click();
  return documents;
}

/** Chooses an action from the Loop header's quiet "Loop actions" menu. */
export async function loopAction(page: Page, label: string): Promise<void> {
  await page.getByRole("button", { name: "Loop actions" }).click();
  await page.getByRole("menuitem", { name: label }).click();
}

/** Opens a Ticket from its card's title; the card's grip and menu carry the title in their names. */
export async function openCard(page: Page, listName: string, title: string): Promise<Locator> {
  await listRegion(page, listName).getByRole("button", { name: title, exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  return dialog;
}

export async function closeDialog(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Close dialog" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
}

/**
 * dnd-kit needs a real pointer gesture; it starts on the card's grip ("Move <title>") and drops
 * onto the column's body, not its header.
 */
export async function dragCardToList(
  page: Page,
  cardTitle: string,
  fromList: string,
  toList: string,
): Promise<void> {
  const grip = cardTile(page, fromList, cardTitle).getByRole("button", {
    name: `Move ${cardTitle}`,
    exact: true,
  });
  const targetBody = listRegion(page, toList).locator("> div").nth(1);
  const gripBox = await grip.boundingBox();
  const targetBox = await targetBody.boundingBox();
  if (!gripBox || !targetBox) throw new Error("Drag source or target is not visible");

  const startX = gripBox.x + gripBox.width / 2;
  const startY = gripBox.y + gripBox.height / 2;
  const endX = targetBox.x + targetBox.width / 2;
  const endY = targetBox.y + Math.min(targetBox.height / 2, 80);

  await page.mouse.move(startX, startY);
  await page.mouse.down();
  // Paced, not a wait for a fault: dnd-kit works out what the pointer is over once a frame, so a
  // step a frame apart (20 ms) passes over each column as a hand does, and the pause before the
  // release lets it settle on the column the pointer ended on.
  for (let step = 1; step <= 20; step += 1) {
    await page.mouse.move(
      startX + ((endX - startX) * step) / 20,
      startY + ((endY - startY) * step) / 20,
    );
    await page.waitForTimeout(20);
  }
  await page.waitForTimeout(150);
  await page.mouse.up();
  await expect(cardTile(page, toList, cardTitle)).toBeVisible();
}

export async function openBoardFromDashboard(page: Page, name: string): Promise<void> {
  await page.getByRole("link", { name: "Boards" }).click();
  await expect(page.getByRole("heading", { name: "Boards", level: 1 })).toBeVisible();
  await page.getByRole("link", { name, exact: true }).click();
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
  await expect(page.getByRole("button", { name: "New Loop" })).toBeVisible();
}

export function boardIdFromUrl(page: Page): string {
  const id = /\/boards\/([0-9a-f-]{36})/.exec(page.url())?.[1];
  if (id === undefined) throw new Error(`No board id in ${page.url()}`);
  return id;
}

export function loopIdFromUrl(page: Page): string {
  const id = /\/boards\/[0-9a-f-]{36}\/loops\/([0-9a-f-]{36})/.exec(page.url())?.[1];
  if (id === undefined) throw new Error(`No loop id in ${page.url()}`);
  return id;
}

export async function resolveLoopId(
  page: Page,
  boardId: string,
  loopName?: string,
): Promise<string> {
  const response = await page.request.get(`/api/v1/boards/${boardId}/loops`);
  const loops = (await response.json()).data as { id: string; name: string }[];
  const match = loopName ? loops.find((loop) => loop.name === loopName) : loops[0];
  if (!match) throw new Error(`No loop found for board ${boardId}`);
  return match.id;
}

export async function csrfToken(page: Page): Promise<string> {
  const cookies = await page.context().cookies();
  const cookie = cookies.find((entry) => entry.name === "tralala_csrf");
  if (!cookie) throw new Error("CSRF cookie missing");
  return cookie.value;
}

/**
 * Puts the signed-in account's appearance back on the default, CareNomad dark, which the other
 * specs expect of the shared administrator. For an `afterEach`, so it runs when a check failed
 * too; without a session (the test never signed in) there is nothing to put back.
 */
export async function restoreAppearance(page: Page): Promise<void> {
  const cookies = await page.context().cookies();
  const csrf = cookies.find((cookie) => cookie.name === "tralala_csrf");
  if (!csrf) return;
  await page.request.put("/api/v1/auth/preferences", {
    headers: { "X-CSRF-Token": csrf.value },
    data: { theme_mode: "dark", theme_kit: "carenomad" },
  });
}

/**
 * Issues an access key in the signed-in person's name, as Settings -> New access key does, and
 * returns the token (shown once). The key expires after a day.
 */
export async function issueToken(page: Page, scopes: string[]): Promise<string> {
  const response = await page.request.post("/api/v1/credentials", {
    headers: { "X-CSRF-Token": await csrfToken(page) },
    data: { name: uniqueName("worker-key"), scopes, expires_in_days: 1 },
  });
  expect(response.status(), await response.text()).toBe(201);
  return ((await response.json()).data as { token: string }).token;
}
