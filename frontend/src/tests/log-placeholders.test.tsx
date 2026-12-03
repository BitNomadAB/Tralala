import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { RepositoriesPage } from "@/features/settings/RepositoriesPage";
import type { Repository } from "@/lib/types";
import { apiPath, ok } from "./msw/envelope";
import { heldAnswers } from "./msw/held";
import { LOG_FACTS, LOG_SETTINGS, logRows, logServer } from "./msw/log";
import { server } from "./msw/server";
import { ADMIN, authFor, renderLogPage } from "./renderLogPage";

describe("the log page before the log has answered", () => {
  it("draws one placeholder for the rows and the number of days, then both", async () => {
    const answers = heldAnswers();
    const rows = logRows(3);
    server.use(...logServer(rows).handlers);
    server.use(
      http.get(apiPath("/log"), async () => {
        await answers.wait();
        return ok(
          { rows, log: LOG_FACTS },
          { total: rows.length, limit: 50, offset: 0, has_more: false },
        );
      }),
      http.get(apiPath("/log/settings"), async () => {
        await answers.wait();
        return ok(LOG_SETTINGS);
      }),
    );
    renderLogPage();
    await waitFor(() => {
      expect(answers.holding()).toBe(2);
    });
    expect(document.querySelectorAll('[aria-busy="true"]')).toHaveLength(1);
    expect(screen.getByText("Loading the log…")).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByLabelText("Days to keep")).toBeNull();
    expect(screen.queryByText("The log holds no rows yet.")).toBeNull();

    answers.release();
    expect(
      await screen.findByRole("table", { name: "The installation's log" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Days to keep")).toHaveValue(30);
    expect(document.querySelector('[aria-busy="true"]')).toBeNull();
  });
});

const REPOSITORY: Repository = {
  id: "repo-hub",
  name: "hub app",
  provider: "github",
  url: "https://github.com/acme/app",
  branch: null,
  enabled: true,
  has_token: false,
  token_hint: null,
  boards: [],
  last_checked_at: null,
  last_check_status: null,
  last_check_detail: null,
  created_at: "2026-11-01T09:00:00Z",
  updated_at: "2026-11-01T09:00:00Z",
};

describe("the repositories page before the list has answered", () => {
  it("draws a placeholder instead of an empty list, then the repositories", async () => {
    const answers = heldAnswers();
    server.use(
      http.get(apiPath("/repositories"), async () => {
        await answers.wait();
        return ok([REPOSITORY]);
      }),
    );
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AuthContext.Provider value={authFor(ADMIN)}>
          <ToastProvider>
            <RepositoriesPage />
          </ToastProvider>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    await waitFor(() => {
      expect(answers.holding()).toBe(1);
    });
    expect(screen.getByText("Loading the repositories…")).toBeInTheDocument();
    expect(screen.queryByText(/No repositories yet/)).toBeNull();

    answers.release();
    expect(await screen.findByText("hub app")).toBeInTheDocument();
    expect(screen.queryByText("Loading the repositories…")).toBeNull();
  });
});
