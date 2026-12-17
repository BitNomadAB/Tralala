import { useEffect, useState } from "react";
import { api, CARD_EVENT_TYPES } from "@/lib/api";
import type { TicketRef } from "@/lib/types";

const COALESCE_MS = 120;

/**
 * Subscribe to one ticket's server-sent events (agent mention work, a person's notes).
 *
 * Events only invalidate the queries; the queries refetch the authoritative state. The browser
 * reconnects on its own and sends `Last-Event-ID`, so the server replays anything missed.
 */
export function useCardEvents(ticket: TicketRef | null, onEvent: () => void): boolean {
  const [live, setLive] = useState(false);
  // The ids, not the ref, are what the subscription follows: a ref built again on each render
  // names the same Ticket.
  const boardId = ticket?.boardId;
  const loopId = ticket?.loopId;
  const cardId = ticket?.cardId;

  useEffect(() => {
    if (!boardId || !loopId || !cardId || typeof EventSource === "undefined") {
      // Nothing to follow: `live` starts false, and the previous subscription's cleanup resets it.
      return;
    }
    const source = new EventSource(api.cardEventsUrl({ boardId, loopId, cardId }));
    let timer: number | undefined;
    const notify = () => {
      if (timer !== undefined) return;
      timer = window.setTimeout(() => {
        timer = undefined;
        onEvent();
      }, COALESCE_MS);
    };
    source.onopen = () => {
      setLive(true);
    };
    source.onerror = () => {
      setLive(false);
    };
    for (const type of CARD_EVENT_TYPES) source.addEventListener(type, notify);
    return () => {
      if (timer !== undefined) window.clearTimeout(timer);
      for (const type of CARD_EVENT_TYPES) source.removeEventListener(type, notify);
      source.close();
      setLive(false);
    };
  }, [boardId, loopId, cardId, onEvent]);

  return live;
}
