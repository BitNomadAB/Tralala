import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { http } from "msw";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { formatTime } from "@/features/settings/logFormat";
import { SettingsPage } from "@/features/settings/SettingsPage";
import type { Actor } from "@/lib/types";
import { ThemeProvider } from "@/themes/ThemeProvider";
import { apiPath, ok } from "./msw/envelope";
import { logRow, logRows, logServer } from "./msw/log";
import { server } from "./msw/server";
import { MEMBER, memberSession } from "./msw/session";
import { ADMIN, addressQuery, authFor, renderLogPage } from "./renderLogPage";

/** The Settings page for `actor`, over a session that answers every card on it. */
function renderSettings(actor: Actor) {
  server.use(
    ...memberSession().handlers,
    http.get(apiPath("/users"), () => ok([])),
    http.get(apiPath("/credentials"), () => ok([])),
  );
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={authFor(actor)}>
        <ThemeProvider>
          <ToastProvider>
            <MemoryRouter>
              <SettingsPage />
            </MemoryRouter>
          </ToastProvider>
        </ThemeProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

/** The table's body rows, without the open rows' details. */
function bodyRows() {
  const table = screen.getByRole("table", { name: "The installation's log" });
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .filter((row) => within(row).queryByRole("button", { expanded: false }) !== null);
}

describe("the Log card under Settings", () => {
  it("links an administrator to the log", async () => {
    renderSettings(ADMIN);
    const link = await screen.findByRole("link", { name: "Open the log" });
    expect(link).toHaveAttribute("href", "/settings/log");
    expect(screen.getByRole("heading", { name: "Log", level: 2 })).toBeInTheDocument();
  });

  it("is not shown to a member", async () => {
    renderSettings(MEMBER);
    expect(await screen.findByRole("heading", { name: "Settings", level: 1 })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open the log" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Log", level: 2 })).not.toBeInTheDocument();
  });
});

describe("the log page", () => {
  it("tells a member in a plain sentence and never asks for the log", () => {
    const log = logServer(logRows(3));
    server.use(...log.handlers);
    renderLogPage("/settings/log", MEMBER);
    expect(screen.getByRole("heading", { name: "Log", level: 1 })).toBeInTheDocument();
    expect(
      screen.getByText("Only an administrator reads this installation's log."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(log.state.queries).toEqual([]);
  });

  it("says the same when the server refuses the log", async () => {
    server.use(...logServer([], { refuse: true }).handlers);
    renderLogPage();
    expect(
      await screen.findByText("Only an administrator reads this installation's log."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows the newest first, fifty rows at a time, with each column", async () => {
    const log = logServer(logRows(3));
    server.use(...log.handlers);
    renderLogPage();
    const table = await screen.findByRole("table", { name: "The installation's log" });
    expect(log.state.queries[0]?.toString()).toBe("sort=ts&order=desc&limit=50&offset=0");
    const headers = within(table)
      .getAllByRole("columnheader")
      .map((header) => header.textContent);
    expect(headers).toEqual([
      "Time",
      "Outcome",
      "HTTP code",
      "Method",
      "Address or event",
      "Time taken",
      "Request id",
    ]);
    expect(within(table).getByRole("columnheader", { name: "Time" })).toHaveAttribute(
      "aria-sort",
      "descending",
    );
    const first = within(bodyRows()[0] ?? table);
    expect(first.getByRole("button", { name: formatTime(logRow(1).ts) })).toBeInTheDocument();
    expect(first.getByText("OK")).toBeInTheDocument();
    expect(first.getByText("/api/v1/boards/1")).toBeInTheDocument();
    expect(first.getByText("12 ms")).toBeInTheDocument();
    expect(first.getByText("req-1")).toBeInTheDocument();
    expect(screen.getByText("Rows 1–3 of 3")).toBeInTheDocument();
  });

  it("shows the event where a line is not a request", async () => {
    const start = logRow(1, {
      event: "app_started",
      method: null,
      path: null,
      status: null,
      duration_ms: null,
      request_id: null,
    });
    server.use(...logServer([start]).handlers);
    renderLogPage();
    await screen.findByText("app_started");
    expect(within(bodyRows()[0] ?? document.body).getAllByText("—")).toHaveLength(4);
  });

  it("sorts by a header, flips the order on a second click and keeps it in the address", async () => {
    const log = logServer(logRows(3));
    server.use(...log.handlers);
    const user = renderLogPage();
    const table = await screen.findByRole("table", { name: "The installation's log" });

    await user.click(within(table).getByRole("button", { name: "HTTP code" }));
    await waitFor(() => expect(log.last()).toBe("sort=status&order=desc&offset=0"));
    expect(within(table).getByRole("columnheader", { name: "HTTP code" })).toHaveAttribute(
      "aria-sort",
      "descending",
    );
    expect(within(table).getByRole("columnheader", { name: "Time" })).toHaveAttribute(
      "aria-sort",
      "none",
    );
    expect(addressQuery()).toBe("sort=status");

    await user.click(within(table).getByRole("button", { name: "HTTP code" }));
    await waitFor(() => expect(log.last()).toBe("sort=status&order=asc&offset=0"));
    expect(addressQuery()).toBe("sort=status&order=asc");

    await user.click(within(table).getByRole("button", { name: "Time taken" }));
    await waitFor(() => expect(log.last()).toBe("sort=duration_ms&order=desc&offset=0"));
    await user.click(within(table).getByRole("button", { name: "Outcome" }));
    await waitFor(() => expect(log.last()).toBe("sort=outcome&order=desc&offset=0"));
  });

  it("pages through the log and keeps the page shown while the next one loads", async () => {
    const log = logServer(logRows(120), { hold: [100] });
    server.use(...log.handlers);
    const user = renderLogPage();
    expect(await screen.findByText("Rows 1–50 of 120")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );

    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Rows 51–100 of 120")).toBeInTheDocument();
    expect(log.last()).toBe("sort=ts&order=desc&offset=50");
    expect(addressQuery()).toBe("page=2");

    // The third page never answers: the second stays on screen, marked as being replaced.
    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(log.last()).toBe("sort=ts&order=desc&offset=100"));
    expect(screen.getByText("Rows 51–100 of 120")).toBeInTheDocument();
    expect(screen.getByText("/api/v1/boards/51")).toBeInTheDocument();
    expect(screen.getByRole("table")).toHaveAttribute("aria-busy", "true");
  });

  it("opens on the page the address names and goes back from it", async () => {
    const log = logServer(logRows(120));
    server.use(...log.handlers);
    const user = renderLogPage("/settings/log?page=3");
    expect(await screen.findByText("Rows 101–120 of 120")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toHaveAttribute("aria-disabled", "true");
    await user.click(screen.getByRole("button", { name: "Previous" }));
    expect(await screen.findByText("Rows 51–100 of 120")).toBeInTheDocument();
    expect(addressQuery()).toBe("page=2");
  });

  it("goes to the last page when the address names one past it", async () => {
    server.use(...logServer(logRows(60)).handlers);
    renderLogPage("/settings/log?page=9");
    expect(await screen.findByText("Rows 51–60 of 60")).toBeInTheDocument();
    expect(addressQuery()).toBe("page=2");
  });

  it("opens a row to show every field of the line as it is", async () => {
    const failed = logRow(7, {
      outcome: "error",
      level: "ERROR",
      status: 500,
      error_code: "internal_error",
      error_message: "Database is locked",
      error_type: "OperationalError",
      trace: [{ file: "app/services/loops.py", line: 42, function: "save" }],
      extra: { board_id: "b-1" },
    });
    server.use(...logServer([failed]).handlers);
    const user = renderLogPage();
    const time = await screen.findByRole("button", { name: formatTime(failed.ts) });
    expect(time).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("Error")).toBeInTheDocument();

    await user.click(time);
    expect(time).toHaveAttribute("aria-expanded", "true");
    const detail = document.getElementById(time.getAttribute("aria-controls") ?? "");
    if (!detail) throw new Error("the open row has no detail");
    const fields = within(detail);
    expect(fields.getByText("error_message").nextElementSibling).toHaveTextContent(
      "Database is locked",
    );
    expect(fields.getByText("tool").nextElementSibling).toHaveTextContent("—");
    expect(fields.getByText("app/services/loops.py:42 in save")).toBeInTheDocument();
    expect(fields.getByText(/"board_id": "b-1"/)).toBeInTheDocument();

    await user.click(time);
    expect(time).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Database is locked")).not.toBeInTheDocument();
  });

  it("says when the log holds nothing yet", async () => {
    server.use(...logServer([]).handlers);
    renderLogPage();
    expect(await screen.findByText("The log holds no rows yet.")).toBeInTheDocument();
  });
});
