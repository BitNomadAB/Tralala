import { renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useDiscussionEvents } from "@/features/discussions/useDiscussionEvents";
import { api, DISCUSSION_EVENT_TYPES } from "@/lib/api";
import { BOARD_ID, LOOP_ID } from "./msw/loops";

/** The browser's EventSource as far as the hooks use it; the newest one is `last`. */
class FakeEventSource {
  static last: FakeEventSource | null = null;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  readonly listeners = new Map<string, () => void>();
  constructor(readonly url: string) {
    FakeEventSource.last = this;
  }
  addEventListener(type: string, listener: () => void) {
    this.listeners.set(type, listener);
  }
  removeEventListener(type: string) {
    this.listeners.delete(type);
  }
  close() {
    this.listeners.clear();
  }
}

describe("the event streams", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("are addressed under the API's base, as the server routes them", () => {
    expect(api.cardEventsUrl({ boardId: BOARD_ID, loopId: LOOP_ID, cardId: "card-1" })).toBe(
      `/api/v1/boards/${BOARD_ID}/loops/${LOOP_ID}/cards/card-1/events`,
    );
    expect(api.discussionEventsUrl(BOARD_ID, "discussion-1")).toBe(
      `/api/v1/boards/${BOARD_ID}/discussions/discussion-1/events`,
    );
  });

  it("follow a discussion at its address and refetch on each of its events", () => {
    vi.useFakeTimers();
    vi.stubGlobal("EventSource", FakeEventSource);
    const onEvent = vi.fn();
    renderHook(() => useDiscussionEvents(BOARD_ID, "discussion-1", onEvent));
    const source = FakeEventSource.last;
    expect(source?.url).toBe(api.discussionEventsUrl(BOARD_ID, "discussion-1"));
    expect([...(source?.listeners.keys() ?? [])]).toEqual([...DISCUSSION_EVENT_TYPES]);
    source?.listeners.get("message_created")?.();
    vi.advanceTimersByTime(200);
    expect(onEvent).toHaveBeenCalledOnce();
  });
});
