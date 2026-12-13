import { expect, test, type Page } from "playwright/test";
import { blockingViolations } from "./axe";
import { activityTab, askGlobally, askOnly, createAgent } from "./discussion";
import { mcpCall } from "./mcp";
import { closedEndpoint } from "./ports";
import {
  addCard,
  boardWithLoop,
  closeDialog,
  createBoard,
  createLoop,
  csrfToken,
  issueToken,
  login,
  openBoardFromDashboard,
  openCard,
  openPlanDocument,
  restoreAppearance,
  settingsLink,
  showTab,
  uniqueName,
} from "./support";

type Kit = "Classic" | "CareNomad" | "MatchMap";
type Mode = "Dark" | "Light";

/** Every kit in both modes. In Classic color-contrast blocks; elsewhere it is an annotation. */
const THEMES: readonly (readonly [Kit, Mode])[] = [
  ["Classic", "Dark"],
  ["Classic", "Light"],
  ["CareNomad", "Dark"],
  ["CareNomad", "Light"],
  ["MatchMap", "Dark"],
  ["MatchMap", "Light"],
];

/** This browser's stored choice, which the signed-out pages show (themes/theme.ts). */
async function storeAppearance(page: Page, kit: Kit, mode: Mode): Promise<void> {
  await page.evaluate(
    ([storedKit, storedMode]) => {
      localStorage.setItem("tralala-theme-kit", storedKit);
      localStorage.setItem("tralala-theme", storedMode);
    },
    [kit.toLowerCase(), mode.toLowerCase()] as const,
  );
  await page.reload();
  await expectAppearance(page, kit, mode);
}

/** The account's choice, made as a person makes it: Settings, Appearance. */
async function chooseAppearance(page: Page, kit: Kit, mode: Mode): Promise<void> {
  await settingsLink(page).click();
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await page
    .getByRole("radiogroup", { name: "Theme kit" })
    .getByRole("radio", { name: new RegExp(`^${kit}`) })
    .click();
  await page
    .getByRole("radiogroup", { name: "Theme mode" })
    .getByRole("radio", { name: new RegExp(`^${mode}`) })
    .click();
  await expectAppearance(page, kit, mode);
  // Two clicks right after each other, and the account keeps both: each save sends only its field.
  await expect
    .poll(async () => {
      const response = await page.request.get("/api/v1/auth/preferences");
      return ((await response.json()) as { data: unknown }).data;
    })
    .toEqual({ theme_mode: mode.toLowerCase(), theme_kit: kit.toLowerCase() });
}

async function expectAppearance(page: Page, kit: Kit, mode: Mode): Promise<void> {
  await expect(page.locator("html")).toHaveAttribute("data-theme-kit", kit.toLowerCase());
  await expect(page.locator("html")).toHaveAttribute("data-theme", mode.toLowerCase());
}

test.describe("accessibility", () => {
  test("the dashboard has no serious or critical axe violations", async ({ page }, testInfo) => {
    await login(page);
    const name = uniqueName("Accessible board");
    await createBoard(page, name);
    await page.getByRole("link", { name: "Boards" }).click();
    await expect(page.getByRole("heading", { name: "Boards", level: 1 })).toBeVisible();
    await expect(page.getByRole("link", { name, exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: /^Waits for you/, level: 2 })).toBeVisible();

    expect(await blockingViolations(page, testInfo)).toEqual([]);
  });

  test("a board page has no serious or critical axe violations", async ({ page }, testInfo) => {
    await login(page);
    const name = uniqueName("Accessible board");
    await boardWithLoop(page, name);
    await openBoardFromDashboard(page, name);
    await expect(page.getByRole("list", { name: "Current Loops" })).toBeVisible();
    await page.getByText("Agents and repositories").click();
    await page.getByRole("button", { name: "Board actions" }).click();
    await expect(page.getByRole("menu", { name: "Board actions" })).toBeVisible();

    expect(await blockingViolations(page, testInfo)).toEqual([]);
  });

  test("a Loop page has no serious or critical axe violations", async ({ page }, testInfo) => {
    await login(page);
    await boardWithLoop(page, uniqueName("Accessible board"));
    await addCard(page, "Todo", "An accessible card");
    await page.getByRole("button", { name: "Loop actions" }).click();
    await expect(page.getByRole("menu", { name: "Loop actions" })).toBeVisible();

    expect(await blockingViolations(page, testInfo)).toEqual([]);
    await page.keyboard.press("Escape");
    await openPlanDocument(page, "Info");
    expect(await blockingViolations(page, testInfo, "axe-loop-plan")).toEqual([]);
    await showTab(page, "Notes");
    expect(await blockingViolations(page, testInfo, "axe-loop-notes")).toEqual([]);
  });

  test("a Ticket over the Kanban has no serious or critical axe violations", async ({
    page,
  }, testInfo) => {
    await login(page);
    await boardWithLoop(page, uniqueName("Accessible board"));
    await addCard(page, "Todo", "An accessible Ticket");
    const dialog = await openCard(page, "Todo", "An accessible Ticket");
    await expect(dialog.getByRole("heading", { name: "An accessible Ticket" })).toBeVisible();
    await expect(dialog.getByLabel("Add a note", { exact: true })).toBeVisible();

    expect(await blockingViolations(page, testInfo)).toEqual([]);
    await dialog.getByRole("tab", { name: "Raw text" }).click();
    expect(await blockingViolations(page, testInfo, "axe-ticket-raw")).toEqual([]);
  });

  test("a discussion over the Kanban and the inbox have no serious or critical axe violations", async ({
    page,
  }, testInfo) => {
    await login(page);
    const { boardId, loopId } = await boardWithLoop(page, uniqueName("Accessible board"));
    await addCard(page, "Todo", "An accessible question");
    const agentName = uniqueName("Accessible Agent");
    await createAgent(page, agentName, await closedEndpoint());
    await page.goto(`/boards/${boardId}/loops/${loopId}`);
    const ticket = await openCard(page, "Todo", "An accessible question");
    await activityTab(ticket, /^Discussions/);
    await ticket.getByRole("button", { name: "Ask the agents" }).first().click();
    const question = `Is this readable? ${uniqueName("Q")}`;
    await askOnly(page, agentName, question);
    const thread = page.getByRole("dialog", { name: question });
    // The round runs in the background and fails at the closed endpoint; the page reads it a poll later.
    const answers = thread.getByRole("list", { name: "Answers" });
    await expect(
      answers.getByText(`${agentName} could not answer: its provider could not be reached.`),
    ).toBeVisible({ timeout: 30_000 });

    expect(await blockingViolations(page, testInfo, "axe-discussion-modal")).toEqual([]);
    await page.goto("/discussions");
    await expect(
      page.getByRole("list", { name: "Waits for your decision" }).getByText(question),
    ).toBeVisible();
    expect(await blockingViolations(page, testInfo, "axe-discussion-inbox")).toEqual([]);
  });

  test("the Discussions page with a global and a private thread has no serious or critical axe violations", async ({
    page,
  }, testInfo) => {
    await login(page);
    const title = uniqueName("An accessible global question");
    const question = "Who answers questions that belong to no project?";
    const { boardId, discussionId: questionId } = await askGlobally(page, title, question);

    // A private thread out of it, with a key of the administrator's own besides the administrator.
    const token = await issueToken(page, ["boards:read", "discussions:read"]);
    const key = (await mcpCall(page, token, "whoami")).actor as { id: string };
    const privateTitle = uniqueName("An accessible private thread");
    const opened = await page.request.post(
      `/api/v1/boards/${boardId}/discussions/${questionId}/private`,
      {
        headers: { "X-CSRF-Token": await csrfToken(page) },
        data: {
          title: privateTitle,
          question: "Can this be read by everyone it concerns?",
          participants: [{ kind: "key", id: key.id }],
        },
      },
    );
    expect(opened.status(), await opened.text()).toBe(201);

    await page.goto("/discussions");
    const global = page.getByRole("list", { name: "Open global threads" });
    await expect(global.getByRole("link", { name: new RegExp(title) })).toBeVisible();
    await expect(global.getByRole("link", { name: new RegExp(privateTitle) })).toContainText(
      "Private",
    );
    expect(await blockingViolations(page, testInfo, "axe-discussions-global")).toEqual([]);

    await global.getByRole("link", { name: new RegExp(title) }).click();
    await expect(page.getByRole("heading", { name: title, level: 1 })).toBeVisible();
    await expect(
      page.getByRole("list", { name: "Private threads" }).getByText(privateTitle),
    ).toBeVisible();
    expect(await blockingViolations(page, testInfo, "axe-global-question")).toEqual([]);
  });

  test("the header with the search list open has no serious or critical axe violations", async ({
    page,
  }, testInfo) => {
    await login(page);
    await boardWithLoop(page, uniqueName("Accessible board"));
    const title = uniqueName("A findable Ticket");
    await addCard(page, "Todo", title);
    await page.getByRole("link", { name: "Boards" }).click();
    await expect(page.getByRole("heading", { name: "Boards", level: 1 })).toBeVisible();
    const field = page.getByRole("combobox", { name: "Search all boards", exact: true });
    await field.fill(title);
    const list = page.getByRole("listbox", { name: "Search results" });
    await expect(
      list.getByRole("group", { name: "Mentioned in other Tickets", exact: true }),
    ).toContainText(title);
    await expect(field).toHaveAttribute("aria-expanded", "true");

    expect(await blockingViolations(page, testInfo, "axe-find-list")).toEqual([]);
  });

  test("the first Tab reaches the skip link, and a new page takes focus on its heading", async ({
    page,
  }) => {
    await login(page);
    // A fresh load: focus starts at the top of the document, not where the login left it.
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Boards", level: 1 })).toBeVisible();
    await expect(page).toHaveTitle("Boards · Tralala");

    await page.keyboard.press("Tab");
    const skip = page.getByRole("link", { name: "Skip to main content" });
    await expect(skip).toBeFocused();
    await expect(skip).toBeVisible();
    await page.keyboard.press("Enter");
    await expect(page.locator("main#main")).toBeFocused();

    await settingsLink(page).click();
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeFocused();
    await expect(page).toHaveTitle("Settings · Tralala");
  });

  test("Settings has no serious or critical axe violations", async ({ page }, testInfo) => {
    await login(page);
    await settingsLink(page).click();
    await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
    await expect(page.getByRole("button", { name: "Change password" })).toBeVisible();

    expect(await blockingViolations(page, testInfo)).toEqual([]);
  });

  test("the log page has no serious or critical axe violations", async ({ page }, testInfo) => {
    await login(page);
    // The sign-in's own requests reach the log through its background writer within seconds.
    // The installation's log is written in the background, so its first row comes a moment later.
    await expect
      .poll(
        async () => {
          const response = await page.request.get("/api/v1/log?limit=1");
          if (!response.ok()) return 0;
          return ((await response.json()) as { meta: { total: number } }).meta.total;
        },
        { timeout: 15_000 },
      )
      .toBeGreaterThan(0);
    await settingsLink(page).click();
    await page.getByRole("link", { name: "Open the log" }).click();
    await expect(page.getByRole("heading", { name: "Log", exact: true, level: 1 })).toBeVisible();
    const table = page.getByRole("table", { name: "The installation's log" });
    await expect(table).toBeVisible();
    await expect(page.getByLabel("Days to keep")).toBeVisible();

    expect(await blockingViolations(page, testInfo, "axe-log")).toEqual([]);
    await table.locator("tbody > tr").first().getByRole("button").click();
    await expect(
      table.locator("tbody > tr").nth(1).getByText("request_id", { exact: true }),
    ).toBeVisible();
    expect(await blockingViolations(page, testInfo, "axe-log-row")).toEqual([]);
  });
});

test.describe("accessibility in each theme", () => {
  // The appearance belongs to the shared administrator account. Put it back on the default even when
  // a check fails, so the specs after this one start from CareNomad, dark, as they expect.
  test.afterEach(async ({ page }) => {
    await restoreAppearance(page);
  });

  for (const [kit, mode] of THEMES) {
    test(`${kit} ${mode.toLowerCase()}: sign-in, dashboard, dialogs, a Loop and a Ticket pass axe`, async ({
      page,
    }, testInfo) => {
      test.setTimeout(120_000);
      const prefix = `axe-${kit.toLowerCase()}-${mode.toLowerCase()}`;
      // Soft, so one run lists every state that fails in this theme, not just the first.
      await page.goto("/login");
      await storeAppearance(page, kit, mode);
      await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
      expect.soft(await blockingViolations(page, testInfo, `${prefix}-login`)).toEqual([]);

      await login(page);
      await chooseAppearance(page, kit, mode);

      await page.getByRole("link", { name: "Boards" }).click();
      await expect(page.getByRole("heading", { name: "Boards", level: 1 })).toBeVisible();
      await page.getByRole("button", { name: "New board" }).click();
      const newBoard = page.getByRole("dialog", { name: "New board" });
      await expect(newBoard.getByLabel("Name")).toBeVisible();
      expect.soft(await blockingViolations(page, testInfo, `${prefix}-new-board`)).toEqual([]);
      const boardName = uniqueName(`${kit} ${mode} board`);
      await newBoard.getByLabel("Name").fill(boardName);
      await newBoard.getByRole("button", { name: "Create board" }).click();
      await expect(page.getByRole("heading", { name: boardName, level: 1 })).toBeVisible();

      await createLoop(page, "Delivery");
      await addCard(page, "Todo", "A themed Ticket");
      expect.soft(await blockingViolations(page, testInfo, `${prefix}-loop`)).toEqual([]);
      const ticket = await openCard(page, "Todo", "A themed Ticket");
      await expect(ticket.getByRole("heading", { name: "A themed Ticket" })).toBeVisible();
      expect.soft(await blockingViolations(page, testInfo, `${prefix}-ticket`)).toEqual([]);
      await closeDialog(page);

      await page.getByRole("link", { name: "Boards" }).click();
      await expect(page.getByRole("link", { name: boardName, exact: true })).toBeVisible();
      await expect(page.getByRole("heading", { name: /^Waits for you/, level: 2 })).toBeVisible();
      expect.soft(await blockingViolations(page, testInfo, `${prefix}-dashboard`)).toEqual([]);

      await settingsLink(page).click();
      await page.getByRole("button", { name: "New access key" }).click();
      const access = page.getByRole("dialog", { name: "New interaction agent access" });
      await access.getByLabel("Agent name").fill(uniqueName(`${kit} ${mode} agent`));
      await access.getByRole("checkbox", { name: "Decide in the editor" }).uncheck();
      await access.getByRole("button", { name: "Create access" }).click();
      const issued = page.getByRole("dialog", { name: "Copy this token now" });
      await expect(issued.getByLabel("New API token")).toBeVisible();
      expect.soft(await blockingViolations(page, testInfo, `${prefix}-issued-token`)).toEqual([]);
      await issued.getByRole("button", { name: "Done" }).click();
      // Not copied, so closing asks first; the journey has no use for the token.
      await issued.getByRole("button", { name: "Close anyway" }).click();
    });
  }
});
