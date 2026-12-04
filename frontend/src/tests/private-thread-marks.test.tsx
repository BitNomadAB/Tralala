import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { WaitsForYou } from "@/features/boards/WaitsForYou";
import { BoardDiscussions } from "@/features/discussions/BoardDiscussions";
import { DiscussionsPage } from "@/features/discussions/DiscussionsPage";
import { boardDiscussionHandlers, boardThread } from "./msw/boardDiscussions";
import { inboxHandler, inboxRow } from "./msw/discussionInbox";
import { globalThread, globalThreadHandlers } from "./msw/globalThreads";
import { QUESTION_ID } from "./msw/privateThreads";
import { server } from "./msw/server";

const PRIVATE = { visibility: "private", parent_discussion_id: QUESTION_ID } as const;

function renderWith(children: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MemoryRouter>{children}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

/** The link of the row that shows `text`. */
async function rowLink(text: string) {
  const found = (await screen.findByText(text)).closest("a");
  if (found === null) throw new Error(`no row link for ${text}`);
  return found;
}

describe("the mark Private on a thread's row", () => {
  it("shows on a private thread in the inbox and under Global threads, and on no other row", async () => {
    server.use(
      inboxHandler([
        inboxRow("p-1", { ...PRIVATE, card_id: null, ticket_key: null }),
        inboxRow("o-1"),
      ]).handler,
      ...globalThreadHandlers([
        globalThread("g-private", "Only between us", PRIVATE),
        globalThread("g-open", "Open to everyone"),
      ]).handlers,
    );
    renderWith(<DiscussionsPage />);
    const decisions = await screen.findByRole("list", { name: "Waits for your decision" });
    expect(within(decisions).getByRole("link", { name: /Private Question p-1\?/ })).toBeVisible();
    expect(within(await rowLink("Question p-1?")).getByText("Private")).toBeVisible();
    expect(within(await rowLink("Question o-1?")).queryByText("Private")).toBeNull();
    expect(within(await rowLink("Only between us")).getByText("Private")).toBeVisible();
    expect(within(await rowLink("Open to everyone")).queryByText("Private")).toBeNull();
  });

  it("shows on a private thread in the board's own list", async () => {
    server.use(
      ...boardDiscussionHandlers([
        boardThread({ id: "b-private", title: "A follow-up", ...PRIVATE }),
        boardThread({ id: "b-open", title: "A question for all" }),
      ]).handlers,
    );
    renderWith(<BoardDiscussions boardId="board-1" readOnly={false} />);
    expect(within(await rowLink("A follow-up")).getByText("Private")).toBeVisible();
    expect(within(await rowLink("A question for all")).queryByText("Private")).toBeNull();
  });

  it("shows on a private thread among what waits for the person on the dashboard", () => {
    renderWith(
      <WaitsForYou
        rows={[]}
        discussions={[inboxRow("p-2", { ...PRIVATE, card_id: null }), inboxRow("o-2")]}
        pending={false}
        failed={0}
      />,
    );
    const list = screen.getByRole("list", { name: "Waits for you" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    const [privateRow, openRow] = rows;
    if (!privateRow || !openRow) throw new Error("two rows expected");
    expect(within(privateRow).getByText("Question p-2?")).toBeVisible();
    expect(within(privateRow).getByText("Private")).toBeVisible();
    expect(within(openRow).queryByText("Private")).toBeNull();
  });
});
