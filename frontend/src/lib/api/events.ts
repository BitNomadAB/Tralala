import type { TicketRef } from "../types";
import { API_BASE } from "./client";

/**
 * The events of a Ticket's stream that change what the view shows: an agent's mention work, and a
 * person's note (`NOTE_EVENT_TYPES` in `backend/app/services/card_notes.py`).
 */
export const CARD_EVENT_TYPES = [
  "agent_started",
  "agent_completed",
  "agent_failed",
  "note_added",
  "note_edited",
  "note_deleted",
] as const;

/** The events of a discussion's stream that change what the thread shows. */
export const DISCUSSION_EVENT_TYPES = [
  "message_created",
  "message_updated",
  "message_deleted",
  "agent_started",
  "agent_completed",
  "agent_failed",
  "vote_recorded",
  "consensus_proposed",
  "discussion_status_changed",
  "human_review_completed",
  "run_started",
  "run_finished",
  "round_completed",
] as const;

/**
 * The server-sent event streams, for an `EventSource`: the browser opens them itself, with the
 * session cookie, so they are addresses rather than requests.
 */
export const eventsApi = {
  cardEventsUrl({ boardId, loopId, cardId }: TicketRef): string {
    return `${API_BASE}/boards/${boardId}/loops/${loopId}/cards/${cardId}/events`;
  },

  discussionEventsUrl(boardId: string, discussionId: string): string {
    return `${API_BASE}/boards/${boardId}/discussions/${discussionId}/events`;
  },
};
