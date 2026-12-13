import { expect, test, type Page } from "playwright/test";
import { mcpCall } from "./mcp";
import { ADMIN, login, restoreAppearance, settingsLink, uniqueName } from "./support";

// The preview updates immediately. Wait for the account save before reloading the page.
async function savedAppearance(page: Page): Promise<unknown> {
  const response = await page.request.get("/api/v1/auth/preferences");
  return ((await response.json()) as { data: unknown }).data;
}

test.describe("settings", () => {
  // The appearance belongs to the shared administrator account. Put it back on the default even
  // when a check fails, so the specs after this one start from CareNomad, dark, as they expect.
  test.afterEach(async ({ page }) => {
    await restoreAppearance(page);
  });

  test("switches themes and persists the choice across reloads", async ({ page }) => {
    await login(page);
    await settingsLink(page).click();

    await expect(page.getByRole("radio", { name: /Dark/ })).toHaveAttribute("aria-checked", "true");
    await page.getByRole("radio", { name: /Light/ }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");

    await expect.poll(() => savedAppearance(page)).toMatchObject({ theme_mode: "light" });
    await page.reload();
    await expect(page.getByRole("radio", { name: /Light/ })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");

    await page.getByRole("radio", { name: /Dark/ }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

    await expect(page.getByRole("radio", { name: /CareNomad/ })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await page.getByRole("radio", { name: /MatchMap/ }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme-kit", "matchmap");

    await expect
      .poll(() => savedAppearance(page))
      .toEqual({ theme_mode: "dark", theme_kit: "matchmap" });
    await page.reload();
    await expect(page.getByRole("radio", { name: /MatchMap/ })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await expect(page.locator("html")).toHaveAttribute("data-theme-kit", "matchmap");

    await page.getByRole("radio", { name: /CareNomad/ }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme-kit", "carenomad");
  });

  test("the appearance choice belongs to the account, not the browser", async ({ page }) => {
    await login(page);
    await settingsLink(page).click();
    await page.getByRole("radio", { name: /MatchMap/ }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme-kit", "matchmap");

    const name = uniqueName("theme").replace(/\s+/g, "-").toLowerCase();
    await page.getByRole("button", { name: "New user" }).click();
    const dialog = page.getByRole("dialog", { name: "New user" });
    await dialog.getByLabel("Username").fill(name);
    await dialog.getByLabel("Initial password").fill("member-password-1");
    await dialog.getByRole("button", { name: "Create user" }).click();
    await expect(page.getByText(name, { exact: false })).toBeVisible();

    const signIn = async (username: string, password: string) => {
      await page.getByRole("button", { name: "Sign out" }).click();
      await page.getByLabel("Username").fill(username);
      await page.getByLabel("Password").fill(password);
      await page.getByRole("button", { name: "Sign in" }).click();
      await expect(page.getByRole("heading", { name: "Boards", level: 1 })).toBeVisible();
    };

    // The new account starts from the default kit even though this browser last showed MatchMap.
    await signIn(name, "member-password-1");
    await expect(page.locator("html")).toHaveAttribute("data-theme-kit", "carenomad");

    // And the administrator's own choice is still there.
    await signIn(ADMIN.username, ADMIN.password);
    await expect(page.locator("html")).toHaveAttribute("data-theme-kit", "matchmap");
  });

  test("edits permissions without rotating a key and shows the change history", async ({
    page,
  }) => {
    await login(page);
    await settingsLink(page).click();
    const agentName = uniqueName("Agent");

    await page.getByRole("button", { name: "New access key" }).click();
    const dialog = page.getByRole("dialog", { name: "New interaction agent access" });
    await dialog.getByLabel("Agent name").fill(agentName);
    await expect(dialog.getByLabel("cards:write")).toBeChecked();
    await dialog.getByRole("button", { name: "Deselect all" }).click();
    await dialog.getByLabel("boards:read").check();
    await dialog.getByLabel("cards:read").check();
    await dialog.getByLabel("cards:write").check();
    await dialog.getByRole("button", { name: "Create access" }).click();

    const issued = page.getByRole("dialog", { name: "Copy this token now" });
    const token = await issued.getByLabel("New API token").inputValue();
    expect(token).toMatch(/^trl_[A-Za-z0-9_-]{20,}$/);
    await issued.getByRole("button", { name: "Done" }).click();
    // Not copied, so closing asks first; the journey read the token from the field.
    await issued.getByRole("button", { name: "Close anyway" }).click();

    const row = page.getByRole("listitem").filter({ hasText: agentName });
    await expect(row).toContainText("boards:read, cards:read, cards:write");
    await expect(row).toContainText("never used");
    await expect(row.getByText("active", { exact: true })).toBeVisible();

    const before = await mcpCall(page, token, "whoami");
    expect(before.scopes).toContain("cards:write");
    const edit = row.getByRole("button", { name: `Edit permissions for ${agentName}` });
    await edit.click();
    const permissions = page.getByRole("dialog", { name: `Permissions for ${agentName}` });
    await expect(permissions.getByLabel("cards:write")).toBeChecked();
    await expect(permissions.getByLabel("loops:read")).not.toBeChecked();
    await permissions.getByRole("button", { name: "Select all" }).click();
    await expect(permissions.getByLabel("Decide in the editor")).toBeChecked();
    await permissions.getByRole("button", { name: "Deselect all" }).click();
    await expect(permissions.getByRole("button", { name: "Save permissions" })).toBeDisabled();
    await permissions.getByLabel("boards:read").check();
    await permissions.getByLabel("loops:read").check();
    await permissions.getByRole("button", { name: "Save permissions" }).click();
    await expect(permissions).toBeHidden();
    await expect(row).toContainText("boards:read, loops:read");
    const after = await mcpCall(page, token, "whoami");
    expect(after.actor).toEqual(before.actor);
    expect(after.scopes).toEqual(["boards:read", "loops:read"]);
    await edit.click();
    await expect(permissions.getByText("Added loops:read")).toBeVisible();
    await expect(permissions.getByText("Removed cards:read, cards:write")).toBeVisible();
    await permissions.getByRole("button", { name: "Cancel" }).click();

    await row.getByRole("button", { name: `Revoke ${agentName}` }).click();
    await page
      .getByRole("dialog", { name: `Revoke ${agentName}?` })
      .getByRole("button", { name: "Revoke key" })
      .click();
    await expect(row.getByText("revoked", { exact: true })).toBeVisible();
  });
});
