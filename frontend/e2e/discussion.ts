import { expect, type Locator, type Page } from "playwright/test";
import { settingsLink } from "./support";

/** An agent created in Settings; at an endpoint that never answers, every round fails. */
export async function createAgent(page: Page, name: string, url: string): Promise<void> {
  await settingsLink(page).click();
  await expect(page.getByRole("heading", { name: "AI agents", level: 2 })).toBeVisible();
  await page.getByRole("link", { name: "New agent" }).click();
  await expect(page.getByRole("heading", { name: "New AI agent", level: 1 })).toBeVisible();
  await page.getByLabel("Agent name").fill(name);
  await page.getByLabel("Role template").selectOption({ label: "QA Engineer" });
  await page.getByLabel("API base URL").fill(url);
  await page.getByLabel("Model identifier").fill("offline-model");
  await page.getByLabel("Timeout (seconds)").fill("5");
  await page.getByRole("button", { name: "Save agent" }).click();
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
}

/**
 * Asks a question in the global threads from the Discussions page, as a person does with Ask
 * globally, and waits for its page; the global board's id and the thread's id.
 */
export async function askGlobally(
  page: Page,
  title: string,
  question: string,
): Promise<{ boardId: string; discussionId: string }> {
  await page.goto("/discussions");
  await page.getByRole("button", { name: "Ask globally" }).click();
  const ask = page.getByRole("dialog", { name: "Ask globally" });
  await ask.getByLabel("Title").fill(title);
  await ask.getByLabel("Question").fill(question);
  await ask.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByRole("heading", { name: title, level: 1 })).toBeVisible();
  const ids = /\/boards\/([0-9a-f-]{36})\/discussions\/([0-9a-f-]{36})/.exec(page.url());
  if (!ids?.[1] || !ids[2]) throw new Error(`No discussion in ${page.url()}`);
  return { boardId: ids[1], discussionId: ids[2] };
}

/** The Ticket's Activity, on the tab whose name matches `tab`; returns the tab's panel. */
export async function activityTab(ticket: Locator, tab: RegExp): Promise<Locator> {
  const activity = ticket.getByRole("region", { name: "Activity" });
  await activity.getByRole("tab", { name: tab }).click();
  const panel = activity.getByRole("tabpanel", { name: tab });
  await expect(panel).toBeVisible();
  return panel;
}

/**
 * Fills the open "Ask the agents" dialog: the agent is chosen to begin with; the other agents
 * the stack holds from other journeys are left out, the question is written, and Ask is pressed.
 * `beforeAsk` runs while the dialog is filled in (an axe check).
 */
export async function askOnly(
  page: Page,
  agentName: string,
  question: string,
  beforeAsk: () => Promise<void> = async () => undefined,
): Promise<void> {
  const ask = page.getByRole("dialog", { name: "Ask the agents" });
  const mine = ask.getByRole("checkbox", { name: `${agentName} QA Engineer` });
  await expect(mine).toBeChecked();
  for (const agent of await ask.getByRole("checkbox").all()) await agent.uncheck();
  await mine.check();
  await ask.getByLabel("Question").fill(question);
  await beforeAsk();
  await ask.getByRole("button", { name: "Ask", exact: true }).click();
}
