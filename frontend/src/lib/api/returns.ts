import type { Card } from "../types";
import { json, request } from "./client";

/**
 * Sending a Ticket's work back from the Loop's review column. A person's act: the server refuses
 * every key (`403 human_action_required`), a Ticket outside the review column
 * (`409 ticket_not_in_review`) and a blank or too long reason (`422 return_reason_required`,
 * `422 return_reason_too_long`).
 */
export const returnsApi = {
  /** Sends the Ticket back to the Loop's first column; answers the Ticket after the return. */
  async returnTicket(
    boardId: string,
    loopId: string,
    cardId: string,
    payload: { version: number; reason: string },
  ): Promise<Card> {
    return json(
      await request<Card>(`/boards/${boardId}/loops/${loopId}/cards/${cardId}/return`, {
        method: "POST",
        body: payload,
      }),
    );
  },
};
