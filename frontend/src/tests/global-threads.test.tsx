import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, type RequestHandler } from "msw";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { DiscussionsPage } from "@/features/discussions/DiscussionsPage";
import type { Discussion } from "@/lib/types";
import { LocationProbe } from "./LocationProbe";
import { inboxHandler } from "./msw/discussionInbox";
import { apiPath, failure } from "./msw/envelope";
import {
  GLOBAL_ID,
  globalBoardMissing,
  globalThread,
  globalThreadHandlers,
} from "./msw/globalThreads";
import { server } from "./msw/server";

/** A thread's page as a stand-in: where the router is, and a way back to the Discussions page. */
function ThreadStandIn() {
  return (
    <>
      <LocationProbe />
      <Link to="/discussions">Back to Discussions</Link>
    </>
  );
}

function renderPage(handlers: RequestHandler[]) {
  server.use(inboxHandler([]).handler, ...handlers);
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/discussions"]}>
          <Routes>
            <Route path="/discussions" element={<DiscussionsPage />} />
            <Route path="/boards/:boardId/discussions/:discussionId" element={<ThreadStandIn />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

function renderGlobal(threads: Discussion[]) {
  const api = globalThreadHandlers(threads);
  return { api, user: renderPage(api.handlers) };
}

async function section() {
  return within(await screen.findByRole("region", { name: /^Global threads/ }));
}

const OPEN = globalThread("g-open", "Which licence text goes in the footer");
const SHUT = globalThread("g-shut", "Where do the release notes live", { status: "closed" });

describe("Global threads on the Discussions page", () => {
  it("says under its heading what it holds and where a question's private threads are", async () => {
    renderGlobal([OPEN]);
    expect(
      (await section()).getByText(
        "Questions that belong to no project. Each can have private threads, listed under the question on its page.",
      ),
    ).toBeVisible();
  });

  it("says a discussion can start here, and lists the open threads, the closed ones under Closed", async () => {
    const { api, user } = renderGlobal([OPEN, SHUT]);
    expect(
      screen.getByText(
        "Where the agents advise. You decide. A discussion starts from a Ticket with Ask the agents, from a board with New discussion, or here with Ask globally when it belongs to no project. A question on a board can have private threads with the agents, people and keys you choose, listed under the question on its page.",
      ),
    ).toBeVisible();
    const part = await section();
    const open = await part.findByRole("list", { name: "Open global threads" });
    const link = within(open).getByRole("link", { name: /Which licence text/ });
    expect(link).toHaveAttribute("href", `/boards/${GLOBAL_ID}/discussions/g-open`);
    expect(within(open).queryByRole("link", { name: /release notes/ })).toBeNull();
    expect(api.state.queries[0]?.get("scope")).toBe("board");
    expect(api.state.queries[0]?.get("state")).toBe("open");

    await user.click(part.getByRole("tab", { name: "Closed" }));
    const closed = await part.findByRole("list", { name: "Closed global threads" });
    expect(within(closed).getByRole("link", { name: /release notes/ })).toHaveTextContent("Closed");
    expect(api.state.queries.at(-1)?.get("state")).toBe("closed");
  });

  it("says so while a filter has no thread", async () => {
    const { user } = renderGlobal([]);
    const part = await section();
    expect(
      await part.findByText("No open global thread. Start one with Ask globally."),
    ).toBeInTheDocument();
    await user.click(part.getByRole("tab", { name: "Closed" }));
    expect(await part.findByText("No closed global thread.")).toBeInTheDocument();
  });

  it("asks globally with a title and the question, opens the thread and lists it", async () => {
    const { api, user } = renderGlobal([]);
    // Answers nothing, so the request goes on to its handler: this one only records it.
    const sent: string[] = [];
    server.use(
      http.all(apiPath("/*"), ({ request }) => {
        sent.push(`${request.method} ${new URL(request.url).pathname}`);
      }),
    );
    await user.click(await screen.findByRole("button", { name: "Ask globally" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Ask globally" }));
    expect(
      dialog.getByText(
        "Ask a question that belongs to no project. It opens a thread under Global threads.",
      ),
    ).toBeInTheDocument();
    // No agents to choose: the question goes to the people.
    expect(dialog.queryByRole("group", { name: "Agents (optional)" })).toBeNull();
    await user.type(dialog.getByRole("textbox", { name: "Title" }), "Shared release calendar");
    await user.type(
      dialog.getByRole("textbox", { name: "Question" }),
      "Should every project share one release calendar?",
    );
    await user.click(dialog.getByRole("button", { name: "Ask" }));

    expect(await screen.findByRole("status", { name: "Location" })).toHaveTextContent(
      `/boards/${GLOBAL_ID}/discussions/asked-1`,
    );
    expect(api.state.created).toEqual([
      {
        title: "Shared release calendar",
        goal: "Should every project share one release calendar?",
        mode: "manual",
        participant_ids: [],
      },
    ]);
    // The server starts the organisation's roles itself: the page never asks for a round.
    expect(sent.filter((entry) => entry.endsWith("/start"))).toEqual([]);
    expect(sent).toContain(`POST /api/v1/boards/${GLOBAL_ID}/discussions`);

    await user.click(screen.getByRole("link", { name: "Back to Discussions" }));
    const open = await (await section()).findByRole("list", { name: "Open global threads" });
    expect(within(open).getByRole("link", { name: /Shared release calendar/ })).toBeInTheDocument();
  });

  it("keeps the form open and says what is missing when a field is empty", async () => {
    const { api, user } = renderGlobal([]);
    await user.click(await screen.findByRole("button", { name: "Ask globally" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Ask globally" }));
    await user.click(dialog.getByRole("button", { name: "Ask" }));
    expect(await dialog.findByText("Write a title.")).toBeInTheDocument();
    expect(dialog.getByText("Write the question.")).toBeInTheDocument();
    expect(api.state.created).toEqual([]);
  });

  it("says quietly that global threads are not available yet, and offers no button", async () => {
    renderPage([globalBoardMissing]);
    const part = await section();
    expect(await part.findByText("Global threads are not available yet.")).toBeInTheDocument();
    expect(part.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("button", { name: "Ask globally" })).toBeNull();
  });

  it("says why when the global board cannot be read, and offers no button", async () => {
    renderPage([
      http.get(apiPath("/boards/global"), () => failure(500, "internal_error", "Server error")),
    ]);
    const part = await section();
    // A failure other than a missing board is asked once more, a second later.
    expect(await part.findByRole("alert", {}, { timeout: 4000 })).toHaveTextContent("Server error");
    expect(screen.queryByRole("button", { name: "Ask globally" })).toBeNull();
  });
});
