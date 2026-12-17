import { http } from "msw";
import { isRecord } from "@/lib/json";
import type { BoardList, Card } from "@/lib/types";
import { ticketCard } from "./cards";
import { apiPath, failure, ok, requestPath } from "./envelope";
import { LOOP_PATH } from "./loops";

/** The Loop's columns and cards as a small server keeps them, and every write sent to it. */
export interface KanbanServer {
  lists: BoardList[];
  cards: Card[];
  writes: { route: string; body: unknown }[];
}

/** The column's cards in their stored order. */
function inColumn(server: KanbanServer, listId: string): Card[] {
  return server.cards.filter((card) => card.list_id === listId);
}

/** Moves `card` to `position` among the other cards of `listId`, as the backend stores a move. */
function moveCard(server: KanbanServer, card: Card, listId: string, position: number): Card {
  const moved = { ...card, list_id: listId, version: card.version + 1 };
  const rest = server.cards.filter((item) => item.id !== card.id);
  const column = rest.filter((item) => item.list_id === listId);
  const before = column[position];
  const at = before ? rest.indexOf(before) : rest.length;
  rest.splice(at, 0, moved);
  server.cards = rest;
  return moved;
}

/** One page of `cards` as the server answers a list: at most `limit` (50 unless asked), all counted. */
function page(cards: Card[], query: URLSearchParams) {
  const limit = Number(query.get("limit") ?? 50);
  const total = cards.length;
  return ok(cards.slice(0, limit), { total, limit, offset: 0, has_more: limit < total });
}

/**
 * Handlers for the Kanban's reads and writes over `server`: the columns, each column's cards, the
 * search, and the moves, renames, archives, restores and new cards, each recorded in
 * `server.writes`. A card's move checks its version (`409 version_conflict`) and raises it. A
 * restored column comes back last, as the backend places it.
 */
export function kanbanHandlers(server: KanbanServer) {
  const record = async (request: Request) => {
    const body: unknown = await request.json().catch(() => null);
    server.writes.push({ route: `${request.method} ${requestPath(request)}`, body });
    return body;
  };
  const archived: BoardList[] = [];
  return [
    http.get(apiPath(`${LOOP_PATH}/lists`), () => ok(server.lists)),
    http.get(apiPath(`${LOOP_PATH}/cards`), ({ request }) => {
      const query = new URL(request.url).searchParams;
      return page(inColumn(server, query.get("list_id") ?? ""), query);
    }),
    http.get(apiPath(`${LOOP_PATH}/search`), ({ request }) => {
      const query = new URL(request.url).searchParams;
      const words = (query.get("q") ?? "").toLowerCase();
      return page(
        server.cards.filter((card) => card.title.toLowerCase().includes(words)),
        query,
      );
    }),
    http.post(apiPath(`${LOOP_PATH}/cards`), async ({ request }) => {
      const body = await record(request);
      if (!isRecord(body) || typeof body.list_id !== "string" || typeof body.title !== "string") {
        return failure(422, "validation_error", "Expected a column and a title");
      }
      const card = ticketCard({
        id: `card-${server.cards.length + 1}`,
        list_id: body.list_id,
        title: body.title,
        ticket_key: null,
        kind: "manual",
      });
      server.cards.push(card);
      return ok(card);
    }),
    http.post(apiPath(`${LOOP_PATH}/cards/:cardId/move`), async ({ request, params }) => {
      const body = await record(request);
      const card = server.cards.find((item) => item.id === params.cardId);
      if (!card || !isRecord(body) || typeof body.list_id !== "string") {
        return failure(404, "not_found", "No such card");
      }
      if (body.version !== card.version) {
        return failure(409, "version_conflict", "The card changed since it was read");
      }
      const position = typeof body.position === "number" ? body.position : 0;
      return ok(moveCard(server, card, body.list_id, position));
    }),
    http.post(apiPath(`${LOOP_PATH}/lists/:listId/move`), async ({ request, params }) => {
      const body = await record(request);
      const list = server.lists.find((item) => item.id === params.listId);
      if (!list || !isRecord(body) || typeof body.position !== "number") {
        return failure(404, "not_found", "No such column");
      }
      const rest = server.lists.filter((item) => item.id !== list.id);
      rest.splice(body.position, 0, list);
      server.lists = rest.map((item, position) => ({ ...item, position }));
      return ok(server.lists);
    }),
    http.post(apiPath(`${LOOP_PATH}/lists`), async ({ request }) => {
      const body = await record(request);
      const first = server.lists[0];
      if (!first || !isRecord(body) || typeof body.name !== "string") {
        return failure(422, "validation_error", "Expected a name");
      }
      const list = { ...first, id: `list-${server.lists.length + 1}`, name: body.name };
      server.lists = [...server.lists, { ...list, position: server.lists.length }];
      return ok(list);
    }),
    http.patch(apiPath(`${LOOP_PATH}/lists/:listId`), async ({ request, params }) => {
      const body = await record(request);
      const name = isRecord(body) && typeof body.name === "string" ? body.name : "";
      server.lists = server.lists.map((item) =>
        item.id === params.listId ? { ...item, name } : item,
      );
      return ok(server.lists.find((item) => item.id === params.listId));
    }),
    http.post(apiPath(`${LOOP_PATH}/lists/:listId/archive`), async ({ request, params }) => {
      await record(request);
      const list = server.lists.find((item) => item.id === params.listId);
      if (list) archived.push(list);
      server.lists = server.lists.filter((item) => item.id !== params.listId);
      return ok(list);
    }),
    http.post(apiPath(`${LOOP_PATH}/lists/:listId/restore`), async ({ request, params }) => {
      await record(request);
      const list = archived.find((item) => item.id === params.listId);
      if (!list) return failure(404, "not_found", "No such column");
      archived.splice(archived.indexOf(list), 1);
      const restored = { ...list, position: server.lists.length };
      server.lists = [...server.lists, restored];
      return ok(restored);
    }),
  ];
}
