import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { BoardDiscussions } from "@/features/discussions/BoardDiscussions";
import { DiscussionsPage } from "@/features/discussions/DiscussionsPage";
import type { Discussion } from "@/lib/types";
import { boardDiscussionHandlers, boardThread } from "./msw/boardDiscussions";
import { inboxHandler } from "./msw/discussionInbox";
import { globalThread, globalThreadHandlers } from "./msw/globalThreads";
import { BOARD_ID } from "./msw/loops";
import { server } from "./msw/server";

/** `count` open threads, newest activity first. */
function threads(count: number, make: (id: string, title: string) => Discussion): Discussion[] {
  return Array.from({ length: count }, (_, index) => {
    const thread = make(`t-${index + 1}`, `Question ${index + 1}`);
    const at = new Date(Date.UTC(2026, 10, 8, 11, 0) - index * 60_000).toISOString();
    return { ...thread, last_activity_at: at, updated_at: at };
  });
}

function renderWith(element: ReactNode) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MemoryRouter>{element}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

/** The board's own discussions over a server that sends at most 50 and counts them all. */
function renderBoard(all: Discussion[]) {
  server.use(...boardDiscussionHandlers(all).handlers);
  renderWith(<BoardDiscussions boardId={BOARD_ID} readOnly />);
}

const boardThreads = (count: number) =>
  threads(count, (id, title) => boardThread({ id, title, card_id: null }));

describe("a board's thread list", () => {
  it("says how many threads it shows of how many there are when the list is cut", async () => {
    renderBoard(boardThreads(60));
    const region = await screen.findByRole("region", { name: "Discussions" });
    expect(await within(region).findByText("50 of 60 threads are shown.")).toBeInTheDocument();
  });

  it("says nothing more when every thread is shown", async () => {
    renderBoard(boardThreads(3));
    const region = await screen.findByRole("region", { name: "Discussions" });
    await within(region).findByText("Question 3");
    expect(within(region).queryByText(/threads are shown/)).toBeNull();
  });
});

describe("the global threads", () => {
  it("say how many they show of how many there are when the list is cut", async () => {
    server.use(
      inboxHandler([]).handler,
      ...globalThreadHandlers(threads(60, globalThread)).handlers,
    );
    renderWith(<DiscussionsPage />);
    const region = await screen.findByRole("region", { name: /^Global threads/ });
    expect(await within(region).findByText("50 of 60 threads are shown.")).toBeInTheDocument();
  });
});
