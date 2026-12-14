import type http from "node:http";
import { expect, test, type Browser, type Page } from "playwright/test";
import { askGlobally } from "./discussion";
import { mcpCall, mcpRefusal, rowsOf, type ToolAnswer } from "./mcp";
import {
  ROLE_RECOMMENDATION,
  routeRolesTo,
  SLOW_MODEL,
  standInBaseUrl,
  startStandInModel,
  stopStandInModel,
} from "./stand-in-model";
import { csrfToken, issueToken, login, uniqueName } from "./support";

/**
 * A question that belongs to no project, asked in the web: the organisation's role (the stand-in
 * model as Coordinator) answers it and routes it to a project board. Only a key that worked with
 * that board is told of it, another key may not write in it, and a private thread out of it is
 * read by the key that takes part and by a person, never by a key outside it.
 */
let server: http.Server | null = null;
let roleId: string | null = null;

const KEY_SCOPES = ["boards:read", "loops:read", "discussions:read", "discussions:write"];

interface Notice {
  discussion_id: string;
  reason: string;
}

interface Key {
  token: string;
  name: string;
}

test.beforeAll(async () => {
  server = await startStandInModel();
});

test.afterAll(async ({ browser }) => {
  routeRolesTo(null);
  // The role answers every global thread while it is enabled; the journeys after this one ask
  // without it.
  if (roleId !== null) {
    const page = await browser.newPage();
    await login(page);
    const removed = await page.request.delete(`/api/v1/agents/${roleId}`, {
      headers: { "X-CSRF-Token": await csrfToken(page) },
    });
    expect(removed.ok(), await removed.text()).toBe(true);
    await page.close();
    roleId = null;
  }
  await stopStandInModel(server);
});

/** The Coordinator as an agent at the stand-in model, so it answers a global thread; its name. */
async function createRole(page: Page): Promise<string> {
  const templates = (await (await page.request.get("/api/v1/role-templates")).json()).data as {
    id: string;
    builtin_key?: string | null;
  }[];
  const coordinator = templates.find((entry) => entry.builtin_key === "coordinator");
  if (!coordinator) throw new Error("The Coordinator role is not seeded");
  const name = uniqueName("Coordinator");
  const created = await page.request.post("/api/v1/agents", {
    headers: { "X-CSRF-Token": await csrfToken(page) },
    data: {
      name,
      connection_type: "openai_compatible",
      base_url: standInBaseUrl(),
      model: SLOW_MODEL,
      role_template_id: coordinator.id,
    },
  });
  expect(created.status(), await created.text()).toBe(201);
  roleId = ((await created.json()) as { data: { id: string } }).data.id;
  return name;
}

/** A member signed in in a browser of their own, whose keys are not the administrator's. */
async function signInMember(page: Page, browser: Browser): Promise<Page> {
  const name = uniqueName("member").replace(/\s+/g, "-").toLowerCase();
  const password = "member-password-1";
  const created = await page.request.post("/api/v1/users", {
    headers: { "X-CSRF-Token": await csrfToken(page) },
    data: { name, password, role: "member" },
  });
  expect(created.status(), await created.text()).toBe(201);
  const member = await (await browser.newContext()).newPage();
  await member.goto("/login");
  await member.getByLabel("Username").fill(name);
  await member.getByLabel("Password").fill(password);
  await member.getByRole("button", { name: "Sign in" }).click();
  await expect(member.getByRole("heading", { name: "Boards", level: 1 })).toBeVisible();
  return member;
}

/** A key the member issues, with the name its messages and a thread's members show. */
async function memberKey(member: Page, page: Page): Promise<Key> {
  const token = await issueToken(member, KEY_SCOPES);
  const who = await mcpCall(page, token, "whoami");
  return { token, name: (who.actor as { name: string }).name };
}

/** The threads that wait for the key, read on every board through list_boards. */
async function notices(page: Page, token: string): Promise<Notice[]> {
  const answer = await mcpCall(page, token, "list_boards");
  const found = answer.notices as ToolAnswer | undefined;
  return found === undefined ? [] : rowsOf<Notice>(found, "threads");
}

test("a global question is answered by a role, routed, and followed up in a private thread", async ({
  page,
  browser,
}) => {
  test.setTimeout(120_000);
  await login(page);
  const role = await createRole(page);

  // A project board with a description, which the role routes the question to.
  const boardName = uniqueName("Payments");
  const created = await page.request.post("/api/v1/boards", {
    headers: { "X-CSRF-Token": await csrfToken(page) },
    data: { name: boardName, description: "Card payments and refunds for the shop." },
  });
  expect(created.status(), await created.text()).toBe(201);
  const boardId = ((await created.json()) as { data: { id: string } }).data.id;
  routeRolesTo(boardName);

  // Two keys of another person: the first works with the project board, the second with nothing.
  const member = await signInMember(page, browser);
  const worker = await memberKey(member, page);
  const outsider = await memberKey(member, page);
  await mcpCall(page, worker.token, "read_board", { board_id: boardId });

  // A person asks globally; the role answers and routes the question to the project board.
  const title = uniqueName("Who owns refunds");
  const question = "Which team should answer questions about refunds?";
  const { boardId: globalId, discussionId: questionId } = await askGlobally(page, title, question);
  await expect(page.getByText(ROLE_RECOMMENDATION, { exact: true })).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByText(`Routed to ${boardName}`)).toBeVisible();
  await expect(page.getByText("The organisation's roles answered.")).toBeVisible();

  await page.goto("/discussions");
  const globalThreads = page.getByRole("list", { name: "Open global threads" });
  const row = globalThreads.getByRole("listitem").filter({ hasText: title });
  await expect(row).toContainText(`1 answer from ${role}`);

  // Only the key that worked with the routed board is told, and only it may write there.
  expect(await notices(page, worker.token)).toContainEqual(
    expect.objectContaining({ discussion_id: questionId, reason: "routed_question" }),
  );
  expect((await notices(page, outsider.token)).map((notice) => notice.discussion_id)).not.toContain(
    questionId,
  );
  const refused = await mcpRefusal(page, outsider.token, "reply_discussion", {
    board_id: globalId,
    discussion_id: questionId,
    for_ai: "I would like to answer this.",
    for_you: "I would like to answer this.",
  });
  expect(refused.code).toBe("routed_elsewhere");
  expect(refused.details.routed_to).toEqual([{ id: boardId, name: boardName }]);

  // A person opens a private thread out of the question with the key that works there.
  await page.goto(`/boards/${globalId}/discussions/${questionId}`);
  const privates = page.getByRole("region", { name: /^Private threads/ });
  await expect(
    privates.getByText("No private thread has been opened out of this question."),
  ).toBeVisible();
  await privates.getByRole("button", { name: "Open a private thread" }).click();
  const opening = page.getByRole("dialog", { name: "Open a private thread" });
  const privateTitle = uniqueName("Refund owners");
  await opening.getByLabel("Title").fill(privateTitle);
  await opening.getByLabel("Question").fill("Can your team take the refund questions?");
  const keys = opening.getByRole("group", { name: "Keys" });
  await keys
    .getByRole("checkbox", { name: `${worker.name} works with ${boardName}`, exact: true })
    .check();
  await expect(keys.getByRole("checkbox", { name: new RegExp(outsider.name) })).toHaveCount(0);
  await opening.getByRole("button", { name: "Open private thread" }).click();

  await expect(page.getByRole("heading", { name: privateTitle, level: 1 })).toBeVisible();
  const privateId = /\/discussions\/([0-9a-f-]{36})/.exec(page.url())?.[1] ?? "";
  expect(privateId).not.toBe(questionId);
  await expect(page.getByText("Private", { exact: true }).first()).toBeVisible();
  const followUp = page.getByText("Follow-up to").getByRole("link", { name: title, exact: true });
  await expect(followUp).toBeVisible();
  await expect(page.getByText("Taking part:")).toContainText(`${worker.name} (key)`);

  // The key that takes part is told and reads it; a key outside gets the answer for no thread.
  expect(await notices(page, worker.token)).toContainEqual(
    expect.objectContaining({ discussion_id: privateId, reason: "private_thread" }),
  );
  const read = await mcpCall(page, worker.token, "read_discussion", {
    board_id: globalId,
    discussion_id: privateId,
  });
  expect(read.private).toBe(true);
  const hidden = await mcpRefusal(page, outsider.token, "read_discussion", {
    board_id: globalId,
    discussion_id: privateId,
  });
  const missing = await mcpRefusal(page, outsider.token, "read_discussion", {
    board_id: globalId,
    discussion_id: crypto.randomUUID(),
  });
  expect(hidden).toEqual(missing);
  expect(hidden.code).toBe("not_found");

  // The person reads it under the question.
  await followUp.click();
  await expect(page.getByRole("heading", { name: title, level: 1 })).toBeVisible();
  const listed = page
    .getByRole("list", { name: "Private threads" })
    .getByRole("listitem")
    .filter({ hasText: privateTitle });
  await expect(listed).toContainText("Open");
  // The row names who opened it, the person, and says nobody has replied yet.
  await expect(listed).toContainText(/Opened by .+ \(person\)/);
  await expect(listed).toContainText("No replies");
  await member.context().close();
});
