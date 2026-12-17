import { http } from "msw";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { cardTools, loopTools } from "@/webmcp/tools";
import type { McpTool } from "@/webmcp/toolSchema";
import { CARD_ID, CARD_PATH, ticketCard } from "./msw/cards";
import { apiPath, ok, requestPath } from "./msw/envelope";
import { BOARD_ID, LOOP_ID, LOOP_PATH } from "./msw/loops";
import { server } from "./msw/server";

const REFUSED = "priority is one of none, low, medium, high, urgent";

/** Every request the tools sent, as "METHOD /path?query", with its JSON body when it had one. */
let sent: { route: string; body: unknown }[] = [];

beforeEach(() => {
  sent = [];
  const record = async (request: Request) => {
    const url = new URL(request.url);
    const body: unknown = request.method === "GET" ? null : await request.json();
    sent.push({ route: `${request.method} ${requestPath(request)}${url.search}`, body });
  };
  server.use(
    http.patch(apiPath(CARD_PATH), async ({ request }) => {
      await record(request);
      return ok(ticketCard());
    }),
    http.post(apiPath(`${LOOP_PATH}/cards`), async ({ request }) => {
      await record(request);
      return ok(ticketCard());
    }),
    http.get(apiPath(`${LOOP_PATH}/search`), async ({ request }) => {
      await record(request);
      return ok([]);
    }),
  );
});

afterEach(() => {
  sent = [];
});

function tool(tools: McpTool[], name: string): McpTool {
  const found = tools.find((candidate) => candidate.name === name);
  if (!found) throw new Error(`${name} is not among the tools`);
  return found;
}

const cardTool = (name: string) =>
  tool(
    cardTools({ boardId: BOARD_ID, loopId: LOOP_ID, cardId: CARD_ID, onClose: () => undefined }),
    name,
  );

const loopTool = (name: string) =>
  tool(
    loopTools({
      boardId: BOARD_ID,
      loopId: LOOP_ID,
      loopName: "Session expiry",
      onOpenCard: () => undefined,
    }),
    name,
  );

describe("update_card's priority", () => {
  it("refuses a priority outside the list and sends nothing", async () => {
    await expect(
      cardTool("update_card").execute({ version: 1, priority: "critical" }),
    ).rejects.toThrow(REFUSED);
    expect(sent).toEqual([]);
  });

  it("leaves an absent priority out and sends a listed one", async () => {
    await cardTool("update_card").execute({ version: 1, title: "Expire" });
    await cardTool("update_card").execute({ version: 2, priority: "high" });
    expect(sent.map(({ body }) => body)).toEqual([
      { version: 1, title: "Expire" },
      { version: 2, priority: "high" },
    ]);
  });
});

describe("create_card's priority", () => {
  it("refuses a priority outside the list and sends nothing", async () => {
    await expect(
      loopTool("create_card").execute({ list_id: "todo", title: "Expire", priority: "critical" }),
    ).rejects.toThrow(REFUSED);
    expect(sent).toEqual([]);
  });

  it("creates with none when the priority is absent, and with a listed one", async () => {
    await loopTool("create_card").execute({ list_id: "todo", title: "Expire" });
    await loopTool("create_card").execute({ list_id: "todo", title: "Renew", priority: "urgent" });
    expect(sent.map(({ body }) => body)).toEqual([
      { list_id: "todo", title: "Expire", description: "", priority: "none" },
      { list_id: "todo", title: "Renew", description: "", priority: "urgent" },
    ]);
  });
});

describe("search_cards' priority", () => {
  it("refuses a priority outside the list and sends nothing", async () => {
    await expect(loopTool("search_cards").execute({ priority: "critical" })).rejects.toThrow(
      REFUSED,
    );
    expect(sent).toEqual([]);
  });

  it("searches without the filter when it is absent, and with a listed one", async () => {
    await loopTool("search_cards").execute({ query: "expire" });
    await loopTool("search_cards").execute({ priority: "high" });
    expect(sent.map(({ route }) => route)).toEqual([
      `GET ${LOOP_PATH}/search?q=expire&limit=50`,
      `GET ${LOOP_PATH}/search?priority=high&limit=50`,
    ]);
  });
});
