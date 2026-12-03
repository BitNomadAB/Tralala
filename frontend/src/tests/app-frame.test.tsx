import { render, screen, waitFor, within } from "@testing-library/react";
import { http } from "msw";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { App } from "@/app/App";
import type { HistorySummary } from "@/lib/types";
import { board } from "./msw/boards";
import { apiPath, ok } from "./msw/envelope";
import { heldAnswers } from "./msw/held";
import { server } from "./msw/server";
import { MEMBER, memberSession } from "./msw/session";

const RECORD: HistorySummary = {
  id: "h-1",
  source_kind: "native",
  conformance: "native",
  board_id: "board-1",
  loop_id: "loop-1",
  loop_key: "CH001",
  loop_name: "Checkout",
  qa_status: "accepted",
  completed_at: "2026-11-01T09:00:00Z",
  imported_at: null,
  created_at: "2026-11-01T09:00:00Z",
  content_hash: "a".repeat(64),
  warnings: [],
  label: "",
  without_plan: false,
};

const PAGE = { total: 1, limit: 100, offset: 0, has_more: false };

// The page's own module is loaded before the test, as a browser has its chunk cached: the test is
// about what the app draws while the session and the page's reads are on their way, and a first
// load of the module through vitest's transform can take longer than a `findBy` waits.
beforeAll(async () => {
  await import("@/features/history/HistoryPage");
});

afterEach(() => {
  window.history.replaceState(null, "", "/");
});

// The whole app, as main.tsx renders it. Its query client is the module's own, so this file holds
// one cold load only: a second render would find the session already read.
describe("a signed-in cold load", () => {
  it("draws the header and a page's frame at once, then the page inside the same header", async () => {
    window.history.replaceState(null, "", "/boards/board-1/history");
    const me = heldAnswers();
    server.use(
      ...memberSession().handlers,
      http.get(apiPath("/boards/:boardId"), () => ok(board("board-1", "Platform"))),
      http.get(apiPath("/boards/:boardId/activity"), () => ok([], { ...PAGE, total: 0 })),
      http.get(apiPath("/boards/:boardId/history"), () => ok([RECORD], PAGE)),
    );
    // A later `use` answers first, so the session's read waits for the test.
    server.use(
      http.get(apiPath("/auth/me"), async () => {
        await me.wait();
        return ok(MEMBER);
      }),
    );
    render(<App />);

    await waitFor(() => expect(me.holding()).toBe(1));
    const header = screen.getByRole("banner");
    expect(within(header).getByRole("link", { name: "Boards" })).toBeInTheDocument();
    const main = screen.getByRole("main");
    expect(main.querySelector('[aria-busy="true"] [data-shape="page"]')).not.toBeNull();
    // No line of its own: the page's placeholder says what loads once the page is there.
    expect(within(main).queryByText(/Loading/)).not.toBeInTheDocument();
    expect(screen.queryByText(MEMBER.name)).not.toBeInTheDocument();

    me.release();

    expect(await screen.findByRole("heading", { level: 1, name: "Board history" })).toBeVisible();
    expect(await screen.findByText(/^1 record ·/)).toBeInTheDocument();
    // The header stood through it all: the same element, now with the person's name.
    expect(screen.getByRole("banner")).toBe(header);
    expect(within(header).getByText(MEMBER.name)).toBeInTheDocument();
  });
});
