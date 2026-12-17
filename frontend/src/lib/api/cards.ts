import type {
  ActivityEntry,
  BoardList,
  Card,
  CardDetail,
  Checklist,
  ChecklistItem,
  Comment,
  ListRef,
  MentionJob,
  NewCard,
  PageMeta,
  Priority,
  TicketListFilters,
  TicketRef,
  TicketSearchFilters,
} from "../types";
import { json, request, toQuery } from "./client";

const listPath = ({ boardId, loopId, listId }: ListRef): string =>
  `/boards/${boardId}/loops/${loopId}/lists/${listId}`;

const cardPath = ({ boardId, loopId, cardId }: TicketRef): string =>
  `/boards/${boardId}/loops/${loopId}/cards/${cardId}`;

/** A Loop's lists and Tickets with their checklists, comments, mentions and activity. */
export const cardsApi = {
  async listLists(boardId: string, loopId: string): Promise<BoardList[]> {
    return json(await request<BoardList[]>(`/boards/${boardId}/loops/${loopId}/lists`));
  },

  async createList(boardId: string, loopId: string, name: string): Promise<BoardList> {
    return json(
      await request<BoardList>(`/boards/${boardId}/loops/${loopId}/lists`, {
        method: "POST",
        body: { name },
      }),
    );
  },

  async renameList(list: ListRef, name: string): Promise<BoardList> {
    return json(
      await request<BoardList>(listPath(list), {
        method: "PATCH",
        body: { name },
      }),
    );
  },

  async moveList(list: ListRef, position: number): Promise<BoardList[]> {
    return json(
      await request<BoardList[]>(`${listPath(list)}/move`, {
        method: "POST",
        body: { position },
      }),
    );
  },

  async archiveList(list: ListRef): Promise<BoardList> {
    return json(await request<BoardList>(`${listPath(list)}/archive`, { method: "POST" }));
  },

  /** Brings an archived column back, as the last column of the Loop. */
  async restoreList(list: ListRef): Promise<BoardList> {
    return json(await request<BoardList>(`${listPath(list)}/restore`, { method: "POST" }));
  },

  async listCards(
    boardId: string,
    loopId: string,
    filters: TicketListFilters = {},
  ): Promise<Card[]> {
    return json(
      await request<Card[]>(`/boards/${boardId}/loops/${loopId}/cards?${toQuery(filters)}`),
    );
  },

  /** One page of a column's cards and `total`, how many the same filters find. */
  async listCardPage(
    boardId: string,
    loopId: string,
    params: { list_id: string; limit: number },
  ): Promise<{ items: Card[]; total: number }> {
    const result = await request<Card[]>(
      `/boards/${boardId}/loops/${loopId}/cards?${toQuery(params)}`,
    );
    return { items: result.data, total: result.meta?.total ?? result.data.length };
  },

  async searchCards(
    boardId: string,
    loopId: string,
    filters: TicketSearchFilters,
  ): Promise<{ items: Card[]; meta?: PageMeta | undefined }> {
    const result = await request<Card[]>(
      `/boards/${boardId}/loops/${loopId}/search?${toQuery(filters)}`,
    );
    return { items: result.data, meta: result.meta };
  },

  async getCard(ticket: TicketRef): Promise<CardDetail> {
    const result = await request<CardDetail>(`${cardPath(ticket)}?include=checklists,comments`);
    return result.data;
  },

  async createCard(
    boardId: string,
    loopId: string,
    {
      card,
      idempotencyKey,
    }: {
      card: NewCard;
      /** Sent as `Idempotency-Key`: a repeat with the same key answers the card the first wrote. */
      idempotencyKey?: string | undefined;
    },
  ): Promise<Card> {
    return json(
      await request<Card>(`/boards/${boardId}/loops/${loopId}/cards`, {
        method: "POST",
        body: card,
        ...(idempotencyKey ? { headers: { "Idempotency-Key": idempotencyKey } } : {}),
      }),
    );
  },

  async updateCard(
    ticket: TicketRef,
    payload: {
      version: number;
      title?: string | undefined;
      description?: string | undefined;
      priority?: Priority | undefined;
      due_at?: string | undefined;
      clear_due_at?: boolean;
      completed?: boolean | undefined;
      labels?: string[];
      /** A person's actor id (or an enabled agent's) who owns the Ticket from now on. */
      assignee_actor_id?: string | undefined;
      clear_assignee?: boolean;
    },
  ): Promise<Card> {
    return json(
      await request<Card>(cardPath(ticket), {
        method: "PATCH",
        body: payload,
      }),
    );
  },

  async moveCard(
    ticket: TicketRef,
    payload: { version: number; list_id: string; position: number },
  ): Promise<Card> {
    return json(
      await request<Card>(`${cardPath(ticket)}/move`, {
        method: "POST",
        body: payload,
      }),
    );
  },

  async archiveCard(ticket: TicketRef): Promise<Card> {
    return json(await request<Card>(`${cardPath(ticket)}/archive`, { method: "POST" }));
  },

  async restoreCard(ticket: TicketRef): Promise<Card> {
    return json(await request<Card>(`${cardPath(ticket)}/restore`, { method: "POST" }));
  },

  async addChecklist(ticket: TicketRef, title: string): Promise<Checklist> {
    return json(
      await request<Checklist>(`${cardPath(ticket)}/checklists`, {
        method: "POST",
        body: { title },
      }),
    );
  },

  async addChecklistItem(
    boardId: string,
    checklistId: string,
    text: string,
  ): Promise<ChecklistItem> {
    return json(
      await request<ChecklistItem>(`/boards/${boardId}/checklists/${checklistId}/items`, {
        method: "POST",
        body: { text },
      }),
    );
  },

  async updateChecklistItem(
    boardId: string,
    itemId: string,
    // A new `text` goes with the text it replaces (`expected_text`), or the server refuses it.
    payload: { text?: string; expected_text?: string; completed?: boolean },
  ): Promise<ChecklistItem> {
    return json(
      await request<ChecklistItem>(`/boards/${boardId}/checklist-items/${itemId}`, {
        method: "PATCH",
        body: payload,
      }),
    );
  },

  async addComment(
    ticket: TicketRef,
    content: string,
    /** Sent as `Idempotency-Key`: a repeat with the same key answers the comment it wrote. */
    idempotencyKey?: string,
  ): Promise<Comment> {
    return json(
      await request<Comment>(`${cardPath(ticket)}/comments`, {
        method: "POST",
        body: { content },
        ...(idempotencyKey ? { headers: { "Idempotency-Key": idempotencyKey } } : {}),
      }),
    );
  },

  async listMentions(ticket: TicketRef): Promise<MentionJob[]> {
    return json(await request<MentionJob[]>(`${cardPath(ticket)}/mentions`));
  },

  async retryMention(ticket: TicketRef, jobId: string): Promise<MentionJob> {
    return json(
      await request<MentionJob>(`${cardPath(ticket)}/mentions/${jobId}/retry`, {
        method: "POST",
      }),
    );
  },

  async listActivity(
    boardId: string,
    params: { entity_id?: string | undefined; limit?: number } = {},
  ): Promise<ActivityEntry[]> {
    return json(await request<ActivityEntry[]>(`/boards/${boardId}/activity?${toQuery(params)}`));
  },
};
