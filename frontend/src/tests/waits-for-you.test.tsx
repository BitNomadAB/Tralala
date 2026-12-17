import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, type HttpHandler } from "msw";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { DashboardPage } from "@/features/boards/DashboardPage";
import { WAITS_COLLAPSED_KEY } from "@/features/boards/waitsCollapsed";
import type { DiscussionInboxRow, LoopSummary } from "@/lib/types";
import { announcer } from "./announcer";
import { board, dashboardHandlers, summary } from "./msw/boards";
import { inboxRow } from "./msw/discussionInbox";
import { apiPath, ok } from "./msw/envelope";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";
import { waitingAnswer } from "./msw/waitingLoops";

const AUTH = {
  actor: MEMBER,
  loading: false,
  login: () => Promise.resolve(MEMBER),
  logout: () => Promise.resolve(),
  refresh: () => Promise.resolve(MEMBER),
  addressForgotten: false,
  signOutLocally: () => undefined,
};

const PLATFORM = board("board-1", "Platform");
const WEBSITE = board("board-2", "Website");

/** `count` Loops whose analysis waits for a person's approval: "Loop 01", "Loop 02", … */
function reviews(count: number): LoopSummary[] {
  return Array.from({ length: count }, (_, index) => {
    const number = String(index + 1).padStart(2, "0");
    return summary(`loop-${number}`, `Loop ${number}`, {
      stage: "analysis_review",
      waiting_on: "person",
    });
  });
}

/** `count` discussions that wait for the person's decision: "Question d-1?", … */
function decisions(count: number): DiscussionInboxRow[] {
  return Array.from({ length: count }, (_, index) => inboxRow(`d-${index + 1}`));
}

/** The dashboard over Platform's `loops` and the `discussions`; `overrides` answer first. */
function renderDashboard(
  loops: LoopSummary[],
  discussions: DiscussionInboxRow[] = [],
  overrides: HttpHandler[] = [],
) {
  const { handlers } = dashboardHandlers(
    [PLATFORM, WEBSITE],
    { "board-1": loops, "board-2": [] },
    discussions,
  );
  server.use(...handlers);
  server.use(...overrides);
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={AUTH}>
        <ToastProvider>
          <MemoryRouter initialEntries={["/"]}>
            <DashboardPage />
          </MemoryRouter>
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

/** The list once every row has arrived: `count` in the heading. */
async function waitsList(count: number): Promise<HTMLElement> {
  await screen.findByRole("heading", { name: `Waits for you ${count}` });
  return screen.getByRole("list", { name: "Waits for you" });
}

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.removeItem(WAITS_COLLAPSED_KEY);
});

describe("Waits for you on the dashboard", () => {
  it("lists ten rows a page over the Loops and the discussions, and Next shows the rest", async () => {
    const user = renderDashboard(reviews(15), decisions(5));

    const list = await waitsList(20);
    let rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(10);
    expect(rows[0]).toHaveTextContent("Loop 01");
    expect(rows[9]).toHaveTextContent("Loop 10");
    expect(screen.getByText("1–10 of 20")).toBeInTheDocument();
    const previous = screen.getByRole("button", { name: "Previous" });
    const next = screen.getByRole("button", { name: "Next" });
    expect(previous).toHaveAttribute("aria-disabled", "true");
    expect(next).not.toHaveAttribute("aria-disabled");

    // The person scrolled down the first page; the next one starts at its top.
    list.scrollTop = 80;
    expect(list.scrollTop).toBe(80);
    await user.click(next);
    expect(list.scrollTop).toBe(0);
    rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(10);
    expect(rows[0]).toHaveTextContent("Loop 11");
    expect(rows[4]).toHaveTextContent("Loop 15");
    // The discussions follow the Loops, in the inbox's order.
    expect(rows[5]).toHaveTextContent("Question d-1?");
    expect(rows[9]).toHaveTextContent("Question d-5?");
    expect(screen.getByText("11–20 of 20")).toBeInTheDocument();
    // On the last page Next stays, unavailable, and keeps the focus.
    expect(next).toHaveAttribute("aria-disabled", "true");
    expect(next).toHaveFocus();
    expect(previous).not.toHaveAttribute("aria-disabled");
    await waitFor(() => {
      expect(announcer()).toHaveTextContent("Showing 11–20 of 20.");
    });

    // An unavailable Next does nothing; Previous goes back to the first page.
    await user.click(next);
    expect(screen.getByText("11–20 of 20")).toBeInTheDocument();
    await user.click(previous);
    expect(within(list).getAllByRole("listitem")[0]).toHaveTextContent("Loop 01");
    expect(screen.getByText("1–10 of 20")).toBeInTheDocument();
  });

  it("shows no paging controls when every row fits on one page", async () => {
    renderDashboard(reviews(6), decisions(4));

    const list = await waitsList(10);
    expect(within(list).getAllByRole("listitem")).toHaveLength(10);
    expect(screen.queryByRole("button", { name: "Previous" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Next" })).toBeNull();
    expect(screen.queryByText(/ of 10$/)).toBeNull();
  });

  it("collapses to its heading and count, remembers it, and expands again", async () => {
    const user = renderDashboard(
      reviews(12),
      [],
      [
        http.get(apiPath("/loops/waiting"), () =>
          ok(waitingAnswer([PLATFORM, WEBSITE], { "board-1": reviews(12) }, ["board-2"])),
        ),
      ],
    );

    await waitsList(12);
    const failedLine = await screen.findByText(/1 board could not be read/);
    const toggle = screen.getByRole("button", { name: "Waits for you" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    const body = document.getElementById(toggle.getAttribute("aria-controls") ?? "");
    expect(body).not.toBeNull();
    expect(screen.getByRole("heading", { level: 2, name: "Waits for you 12" })).toContainElement(
      toggle,
    );

    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("list", { name: "Waits for you" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Next" })).toBeNull();
    expect(failedLine).not.toBeVisible();
    expect(body).not.toBeVisible();
    expect(screen.getByRole("heading", { name: "Waits for you 12" })).toBeInTheDocument();
    expect(localStorage.getItem(WAITS_COLLAPSED_KEY)).toBe("true");
    // The boards are still there, now right under the heading.
    expect(screen.getByRole("list", { name: "Boards" })).toBeInTheDocument();

    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("list", { name: "Waits for you" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Next" })).toBeVisible();
    expect(localStorage.getItem(WAITS_COLLAPSED_KEY)).toBeNull();
  });

  it("opens collapsed when this browser remembers it so", async () => {
    localStorage.setItem(WAITS_COLLAPSED_KEY, "true");
    renderDashboard(reviews(3));

    await screen.findByRole("heading", { name: "Waits for you 3" });
    expect(screen.getByRole("button", { name: "Waits for you" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(screen.queryByRole("list", { name: "Waits for you" })).toBeNull();
  });

  it("opens expanded and still collapses when the browser refuses its storage", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("Blocked", "SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("Blocked", "SecurityError");
    });
    const user = renderDashboard(reviews(3));

    await waitsList(3);
    const toggle = screen.getByRole("button", { name: "Waits for you" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("list", { name: "Waits for you" })).toBeNull();
  });
});
