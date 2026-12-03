import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "playwright/test";
import { csrfToken, issueToken, login, uniqueName } from "./support";

/** How long a row may take to reach the log: the background writer stores it within seconds. */
const STORED_WITHIN = 15_000;

/**
 * Reports an error from the web as a page's error box does (`app/errorReporting.ts`) and returns
 * the id of that request, which the row from the web carries.
 */
async function reportWebError(page: Page, name: string): Promise<string> {
  const response = await page.request.post("/api/v1/log/client-errors", {
    headers: { "X-CSRF-Token": await csrfToken(page) },
    data: {
      name,
      message: "A journey threw this on purpose",
      component_stack: "at LogJourney\nat RouteErrorBoundary",
      route: "/boards/:boardId",
      build: "unknown",
    },
  });
  expect(response.status(), await response.text()).toBe(204);
  const requestId = response.headers()["x-request-id"];
  expect(requestId).toBeTruthy();
  return requestId ?? "";
}

/** Waits until the log holds a row for `query`: rows are written in the background. */
async function waitForRows(page: Page, query: Record<string, string>): Promise<void> {
  const search = new URLSearchParams(query).toString();
  await expect
    .poll(
      async () => {
        const response = await page.request.get(`/api/v1/log?${search}`);
        if (!response.ok()) return 0;
        return ((await response.json()) as { meta: { total: number } }).meta.total;
      },
      { timeout: STORED_WITHIN },
    )
    .toBeGreaterThan(0);
}

/** Opens the log as an administrator does: Settings, the card Log, Open the log. */
async function openLogFromSettings(page: Page): Promise<void> {
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Log", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Open the log" }).click();
  await expect(page.getByRole("heading", { name: "Log", exact: true, level: 1 })).toBeVisible();
  await expect(page).toHaveURL(/\/settings\/log/);
}

/** Exports the selection in `form` and returns the file's name and its content. */
async function exportLog(
  page: Page,
  form: "For a public report" | "Complete",
): Promise<{ name: string; file: Record<string, unknown> }> {
  const card = page.getByRole("region", { name: "Export" });
  await card.getByRole("radio", { name: form }).check();
  const downloading = page.waitForEvent("download");
  await card.getByRole("link", { name: "Export" }).click();
  const download = await downloading;
  const saved = await download.path();
  const file = JSON.parse(await readFile(saved, "utf8")) as Record<string, unknown>;
  return { name: download.suggestedFilename(), file };
}

test("an administrator finds an error in the log by its request id and exports it", async ({
  page,
}) => {
  await login(page);
  const errorName = uniqueName("JourneyError").replace(/\s+/g, "-");
  const requestId = await reportWebError(page, errorName);
  await waitForRows(page, { q: requestId, outcome: "error" });

  await openLogFromSettings(page);
  const main = page.getByRole("main");
  const table = main.getByRole("table", { name: "The installation's log" });
  await expect(table).toBeVisible();
  // The line over the table names the build, or says the stack runs without a stamp.
  await expect(
    main.getByText(/This build carries no stamp\.|Build [0-9a-f]{7,40} \d{4}-\d{2}-\d{2}\./),
  ).toBeVisible();

  await main.getByLabel("Outcome").selectOption({ label: "Errors" });
  await expect(page).toHaveURL(/outcome=error/);
  await main.getByLabel("Search", { exact: true }).fill(requestId);
  await expect(page).toHaveURL(new RegExp(`q=${requestId}`));

  // The request wrote two rows: its http_request line (OK) and the error from the web. Only the
  // error is left once both filters apply.
  const rows = table.locator("tbody > tr");
  await expect(rows).toHaveCount(1);
  const row = rows.first();
  await expect(row.getByRole("cell", { name: requestId })).toBeVisible();
  await expect(row.getByText("Error", { exact: true })).toBeVisible();
  await expect(row.getByText("/boards/:boardId")).toBeVisible();

  await row.getByRole("button").click();
  await expect(row.getByRole("button")).toHaveAttribute("aria-expanded", "true");
  const detail = table.locator("tbody > tr").nth(1);
  await expect(detail.getByText(errorName, { exact: true })).toBeVisible();
  await expect(detail.getByText("web_error_caught", { exact: true })).toBeVisible();
  await expect(detail.getByText("A journey threw this on purpose", { exact: true })).toBeVisible();

  const shared = await exportLog(page, "For a public report");
  expect(shared.name).toMatch(/^tralala-log-\d{4}-\d{2}-\d{2}-public\.json$/);
  expect(shared.file.form).toBe("public");
  expect(shared.file.filters).toMatchObject({ outcome: "error", q: requestId });
  expect(shared.file.row_count).toBe(1);
  const [publicRow] = shared.file.rows as Record<string, unknown>[];
  expect(publicRow).toMatchObject({ request_id: requestId, error_type: errorName, source: "web" });
  expect(publicRow).not.toHaveProperty("actor_id");
  expect(publicRow).not.toHaveProperty("error_message");
  expect(publicRow).not.toHaveProperty("extra");

  const complete = await exportLog(page, "Complete");
  expect(complete.name).toMatch(/-full\.json$/);
  const [fullRow] = complete.file.rows as Record<string, unknown>[];
  expect(fullRow).toMatchObject({
    request_id: requestId,
    error_message: "A journey threw this on purpose",
  });
  expect(fullRow?.actor_id).toBeTruthy();
});

test("a member does not see the log in Settings and does not reach it", async ({
  page,
  browser,
}) => {
  await login(page);
  const name = uniqueName("reader").replace(/\s+/g, "-").toLowerCase();
  const password = "reader-password-1";
  const created = await page.request.post("/api/v1/users", {
    headers: { "X-CSRF-Token": await csrfToken(page) },
    data: { name, password, role: "member" },
  });
  expect(created.status(), await created.text()).toBe(201);

  const member = await browser.newContext();
  const memberPage = await member.newPage();
  await memberPage.goto("/login");
  await memberPage.getByLabel("Username").fill(name);
  await memberPage.getByLabel("Password").fill(password);
  await memberPage.getByRole("button", { name: "Sign in" }).click();
  await expect(memberPage.getByRole("heading", { name: "Boards", level: 1 })).toBeVisible();

  await memberPage.getByRole("link", { name: "Settings" }).click();
  await expect(memberPage.getByRole("heading", { name: "Your password" })).toBeVisible();
  await expect(memberPage.getByRole("heading", { name: "Log", exact: true })).toHaveCount(0);
  await expect(memberPage.getByRole("link", { name: "Open the log" })).toHaveCount(0);

  await memberPage.goto("/settings/log");
  await expect(
    memberPage.getByRole("heading", { name: "Log", exact: true, level: 1 }),
  ).toBeVisible();
  await expect(
    memberPage.getByText("Only an administrator reads this installation's log."),
  ).toBeVisible();
  await expect(memberPage.getByRole("table")).toHaveCount(0);

  const asMember = await memberPage.request.get("/api/v1/log");
  expect(asMember.status()).toBe(403);
  expect((await asMember.json()).error.code).toBe("admin_required");
  await member.close();

  // An administrator's own key does not open it either; it is sent without the session's cookie.
  const token = await issueToken(page, ["boards:read"]);
  const keyOnly = await browser.newContext();
  const asKey = await keyOnly.request.get("/api/v1/log", {
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(asKey.status()).toBe(403);
  expect((await asKey.json()).error.code).toBe("admin_required");
  await keyOnly.close();
});
