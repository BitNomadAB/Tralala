import type { Card, TicketFace, TicketRef, Wait, Workplace } from "../types";
import { json, request } from "./client";

const cardPath = ({ boardId, loopId, cardId }: TicketRef): string =>
  `/boards/${boardId}/loops/${loopId}/cards/${cardId}`;

/**
 * A Ticket's face, where its work is done and what it waits for. Each change carries the card's
 * `version` and answers the updated card, so the next change can carry the new one.
 */
export const ticketWorkApi = {
  /**
   * A person's edit of the whole face (the summary included), which the server checks against its
   * template: `422 face_invalid` lists every message in `details.errors`; a token gets `403`.
   */
  async updateFace(ticket: TicketRef, payload: TicketFace & { version: number }): Promise<Card> {
    return json(await request<Card>(cardPath(ticket), { method: "PATCH", body: payload }));
  },

  async setWorkplace(
    ticket: TicketRef,
    payload: { version: number; workplace: Workplace },
  ): Promise<Card> {
    return json(
      await request<Card>(`${cardPath(ticket)}/workplace`, {
        method: "PATCH",
        body: payload,
      }),
    );
  },

  async setWait(
    ticket: TicketRef,
    /** `stop`: a line of the Loop's stop list the wait is for (`422 not_a_stop` otherwise). */
    payload: { version: number; waiting_for: Wait; reason: string; stop?: string | undefined },
  ): Promise<Card> {
    return json(
      await request<Card>(`${cardPath(ticket)}/wait`, {
        method: "PATCH",
        body: payload,
      }),
    );
  },

  /** A person's act: the server refuses it to a token. */
  async clearWait(ticket: TicketRef, payload: { version: number }): Promise<Card> {
    return json(
      await request<Card>(`${cardPath(ticket)}/wait/clear`, {
        method: "POST",
        body: payload,
      }),
    );
  },
};
