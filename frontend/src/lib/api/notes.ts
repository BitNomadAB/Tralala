import type { CardNote, TicketRef } from "../types";
import { json, request } from "./client";

const notesPath = ({ boardId, loopId, cardId }: TicketRef): string =>
  `/boards/${boardId}/loops/${loopId}/cards/${cardId}/notes`;

/**
 * A person's notes on a Ticket. Every write is a person's (a token is refused with
 * `403 human_action_required`); only the author edits or deletes a note (`note_author_only`), an
 * edit carries the version it read (`409 version_conflict`), and a completed, cancelled or archived
 * Loop refuses every write (`409 loop_read_only`).
 */
export const notesApi = {
  async listCardNotes(ticket: TicketRef): Promise<CardNote[]> {
    return json(await request<CardNote[]>(notesPath(ticket)));
  },

  async addCardNote(ticket: TicketRef, text: string): Promise<CardNote> {
    return json(
      await request<CardNote>(notesPath(ticket), {
        method: "POST",
        body: { text },
      }),
    );
  },

  async editCardNote(
    ticket: TicketRef,
    noteId: string,
    payload: { text: string; version: number },
  ): Promise<CardNote> {
    return json(
      await request<CardNote>(`${notesPath(ticket)}/${noteId}`, {
        method: "PATCH",
        body: payload,
      }),
    );
  },

  async deleteCardNote(ticket: TicketRef, noteId: string): Promise<void> {
    await request(`${notesPath(ticket)}/${noteId}`, { method: "DELETE" });
  },
};
