import { screen, waitFor, within } from "@testing-library/react";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import type { Discussion, DiscussionRoute } from "@/lib/types";
import { boardThread } from "./msw/boardDiscussions";
import { board } from "./msw/boards";
import { apiPath, ok } from "./msw/envelope";
import { BOARD_ID } from "./msw/loops";
import { server } from "./msw/server";
import { BOARD_PAGE_URL, renderDiscussion } from "./renderDiscussion";

/** The fixture's board, answered as the global one. */
const GLOBAL = board(BOARD_ID, "Global threads", { is_global: true });
const SHOP = board("board-shop", "Shop");
const BILLING = board("board-billing", "Billing");
const OLD = board("board-old", "Old", { status: "archived" });

const NO_ROUTE: DiscussionRoute = {
  boards: [],
  repositories: [],
  agents: [],
  source: null,
  changed_at: null,
};

function routedThread(route: DiscussionRoute, extra: Partial<Discussion> = {}): Discussion {
  return boardThread({
    roles: { state: "answered", reason: null, message: "The organisation's roles answered." },
    route,
    ...extra,
  });
}

/** The thread on the global board, with the board list and the route's PUT answered. */
async function openRouted(thread: Discussion) {
  const sent: unknown[] = [];
  const opened = await renderDiscussion(thread, BOARD_PAGE_URL, [], { board: GLOBAL });
  server.use(
    http.get(apiPath("/boards"), () =>
      ok([SHOP, BILLING, OLD, GLOBAL], { total: 4, limit: 100, offset: 0, has_more: false }),
    ),
    http.put(apiPath(`/boards/${BOARD_ID}/discussions/${thread.id}/route`), async ({ request }) => {
      const body: unknown = await request.json();
      sent.push(body);
      const route: DiscussionRoute = {
        ...NO_ROUTE,
        boards: [{ id: "board-billing", name: "Billing" }],
        source: "person",
        changed_at: "2026-12-02T10:00:00Z",
      };
      return ok({ ...thread, route });
    }),
  );
  return { ...opened, sent };
}

describe("a global thread's route", () => {
  it("shows Routed to with the names and who pointed it out, and where the roles stand", async () => {
    await openRouted(
      routedThread({
        boards: [{ id: "board-shop", name: "Shop" }],
        repositories: [{ id: "repo-api", name: "shop-api" }],
        agents: [],
        source: "role",
        changed_at: "2026-12-02T09:00:00Z",
      }),
    );
    expect(screen.getByText("The organisation's roles answered.")).toBeInTheDocument();
    const line = screen.getByText(/^Routed to/);
    expect(line).toHaveTextContent(
      "Routed to Shop, shop-api · pointed out by the organisation's roles",
    );
  });

  it("says when the thread is not routed and that no role is set up", async () => {
    await openRouted(
      routedThread(NO_ROUTE, {
        roles: {
          state: "no_roles",
          reason: "no_organisation_role",
          message:
            "No organisation role is set up, so no agent answers here. The thread stays open for everyone.",
        },
      }),
    );
    expect(
      screen.getByText(
        "No organisation role is set up, so no agent answers here. The thread stays open for everyone.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Not routed: the thread stays global.")).toBeInTheDocument();
  });

  it("lets a person change the route to a project board", async () => {
    const { user, sent } = await openRouted(routedThread(NO_ROUTE));
    await user.click(screen.getByRole("button", { name: "Change route" }));
    const choice = await screen.findByRole("listbox", { name: "Route to" });
    const options = within(choice)
      .getAllByRole("option")
      .map((option) => option.textContent);
    // The global board and an archived one are not offered.
    expect(options).toEqual(["No route, stays global", "Shop", "Billing"]);
    await user.click(within(choice).getByRole("option", { name: "Billing" }));
    await waitFor(() => expect(sent).toEqual([{ boards: ["board-billing"] }]));
    expect(await screen.findByText(/^Routed to/)).toHaveTextContent(
      "Routed to Billing · set by a person",
    );
  });

  it("is not shown on a thread outside the global threads", async () => {
    await renderDiscussion(boardThread(), BOARD_PAGE_URL);
    expect(screen.queryByText(/^Routed to/)).toBeNull();
    expect(screen.queryByText("Not routed: the thread stays global.")).toBeNull();
    expect(screen.queryByRole("button", { name: "Change route" })).toBeNull();
  });
});
