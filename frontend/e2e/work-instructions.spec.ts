import { expect, test } from "playwright/test";
import { boardWithLoop, login, openPlanDocument, uniqueName } from "./support";

/**
 * A Loop's work instruction chosen the way a person chooses it: they save an instruction of their
 * own under Settings, choose it on a Loop's Info and read its text there, keep it after a reload,
 * write a temporary text for this Loop alone, and go back to the default.
 */

const TEXT = "Merge the Loop's branch into master and push it; never deploy.";
const TEMPORARY = "Only commit on the branch; a person merges it.";

test.describe("work instructions", () => {
  test("a person saves one under Settings and chooses it on a Loop", async ({ page }) => {
    test.setTimeout(90_000);
    await login(page);
    const { boardId, loopId } = await boardWithLoop(page, uniqueName("Work board"));
    const name = uniqueName("Merge and push");

    await test.step("the instruction is saved under Settings", async () => {
      await page.goto("/settings");
      await page.getByRole("button", { name: "Add instruction", exact: true }).click();
      const dialog = page.getByRole("dialog", { name: "New work instruction" });
      await dialog.getByLabel("Name", { exact: true }).fill(name);
      await dialog.getByLabel("Instruction", { exact: true }).fill(TEXT);
      await dialog.getByRole("button", { name: "Save instruction" }).click();
      await expect(dialog).toBeHidden();
      await expect(page.getByRole("button", { name: `Edit ${name}` })).toBeVisible();
    });

    const section = page.getByRole("region", { name: "How far the work goes" });
    const choice = section.getByRole("combobox", { name: "Work instruction" });

    await test.step("the Loop holds the default until the person chooses theirs", async () => {
      await page.goto(`/boards/${boardId}/loops/${loopId}`);
      await openPlanDocument(page, "Info");
      await expect(choice.locator("option:checked")).toHaveText("Default");
      await expect(section.getByText("Work on a branch of this Loop's own")).toBeVisible();
      await choice.selectOption({ label: name });
      await expect(section.getByText(TEXT)).toBeVisible();
      await page.reload();
      await expect(choice.locator("option:checked")).toHaveText(name);
      await expect(section.getByText(TEXT)).toBeVisible();
    });

    await test.step("a temporary text for this Loop alone replaces it", async () => {
      await choice.selectOption({ label: "Temporary" });
      await section
        .getByRole("textbox", { name: "Temporary work instruction", exact: true })
        .fill(TEMPORARY);
      await section.getByRole("button", { name: "Save", exact: true }).click();
      await expect(section.getByText(TEMPORARY)).toBeVisible();
      await expect(section.getByRole("textbox")).toHaveCount(0);
      await expect(choice.locator("option:checked")).toHaveText("Temporary");
    });

    await test.step("Default brings the default text back", async () => {
      await choice.selectOption({ label: "Default" });
      await expect(section.getByText("Work on a branch of this Loop's own")).toBeVisible();
      await page.reload();
      await expect(choice.locator("option:checked")).toHaveText("Default");
    });
  });
});
