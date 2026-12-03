import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { HistoryPage } from "@/features/history/HistoryPage";
import { AgentEditorPage } from "@/features/settings/AgentEditorPage";
import { RoleTemplateEditorPage } from "@/features/settings/RoleTemplateEditorPage";
import { TemplateEditorPage } from "@/features/settings/TemplateEditorPage";
import type { Agent, BoardTemplate, HistorySummary, RoleTemplate } from "@/lib/types";
import { board } from "./msw/boards";
import { apiPath, ok } from "./msw/envelope";
import { heldAnswers } from "./msw/held";
import { server } from "./msw/server";

const AT = "2026-11-01T09:00:00Z";

const ROLE: RoleTemplate = {
  id: "role-1",
  name: "Lead Developer",
  description: "Leads.",
  system_prompt: "You lead.",
  built_in: false,
  builtin_key: null,
  scope: "board",
  customized: false,
  agent_count: 0,
  created_at: AT,
  updated_at: AT,
};

const AGENT: Agent = {
  id: "agent-1",
  name: "Reviewer",
  description: "",
  role_template_id: ROLE.id,
  role_template_name: ROLE.name,
  role_template_scope: "board",
  role_template_updated_at: AT,
  has_role_override: false,
  connection_type: "openai_compatible",
  base_url: "http://127.0.0.1:8080/v1",
  model: null,
  has_api_key: false,
  api_key_hint: null,
  temperature: null,
  max_output_tokens: null,
  timeout_seconds: 180,
  enabled: true,
  last_test_status: null,
  last_test_message: null,
  last_tested_at: null,
  supports_tools: false,
  created_at: AT,
  updated_at: AT,
};

const TEMPLATE: BoardTemplate = {
  id: "template-1",
  name: "Delivery",
  description: "",
  lists: ["Backlog"],
  labels: [],
  created_at: AT,
  updated_at: AT,
  list_count: 1,
};

const RECORD: HistorySummary = {
  id: "h-1",
  source_kind: "native",
  conformance: "native",
  board_id: "board-1",
  loop_id: "loop-1",
  loop_key: "CH001",
  loop_name: "Checkout",
  qa_status: "accepted",
  completed_at: AT,
  imported_at: null,
  created_at: AT,
  content_hash: "a".repeat(64),
  warnings: [],
  label: "",
  without_plan: false,
};

/** `page` at `url` under `path`, with a fresh query client and the toasts. */
function renderAt(url: string, path: string, page: ReactElement) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const { container } = render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MemoryRouter initialEntries={[url]}>
          <Routes>
            <Route path={path} element={page} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { container, user: userEvent.setup() };
}

/** Holds the answer of GET `path` with `data` until the test releases it. */
function holdGet(path: string, data: unknown) {
  const answers = heldAnswers();
  server.use(
    http.get(apiPath(path), async () => {
      await answers.wait();
      return ok(data);
    }),
  );
  return answers;
}

describe("an editor under Settings while what it edits loads", () => {
  it.each([
    ["agent", "/settings/agents/agent-1", "/settings/agents/:agentId", <AgentEditorPage key="a" />],
    [
      "template",
      "/settings/templates/template-1",
      "/settings/templates/:templateId",
      <TemplateEditorPage key="t" />,
    ],
    [
      "role template",
      "/settings/roles/role-1",
      "/settings/roles/:roleId",
      <RoleTemplateEditorPage key="r" />,
    ],
  ])(
    "draws the %s editor's frame with the way back, and its form only once it has come",
    async (what, url, path, page) => {
      const records: Record<string, [string, unknown, RegExp]> = {
        agent: ["/agents/agent-1", AGENT, /^Edit Reviewer/],
        template: ["/templates/template-1", TEMPLATE, /^Edit Delivery/],
        "role template": ["/role-templates/role-1", ROLE, /^Edit Lead Developer/],
      };
      const [route, data, title] = records[what] ?? ["", null, /^$/];
      server.use(http.get(apiPath("/role-templates"), () => ok([ROLE])));
      const answers = holdGet(route, data);
      const { container } = renderAt(url, path, page);

      await waitFor(() => expect(answers.holding()).toBe(1));
      expect(screen.getByText(`Loading the ${what}…`)).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "Settings" })).toBeInTheDocument();
      expect(container.querySelector('[data-shape="form"]')).not.toBeNull();
      expect(screen.queryByRole("heading", { level: 1 })).not.toBeInTheDocument();
      expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /^Save/ })).not.toBeInTheDocument();

      answers.release();
      expect(await screen.findByRole("heading", { level: 1, name: title })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /^Save/ })).toBeInTheDocument();
      expect(container.querySelector('[aria-busy="true"]')).toBeNull();
    },
  );
});

describe("the board's history while it loads", () => {
  it("shows no count before the records have come, then the count and the records", async () => {
    server.use(http.get(apiPath("/boards/:boardId"), () => ok(board("board-1", "Platform"))));
    const answers = heldAnswers();
    server.use(
      http.get(apiPath("/boards/:boardId/history"), async () => {
        await answers.wait();
        return ok([RECORD], { total: 1, limit: 100, offset: 0, has_more: false });
      }),
    );
    renderAt("/boards/board-1/history", "/boards/:boardId/history", <HistoryPage />);

    await waitFor(() => expect(answers.holding()).toBe(1));
    expect(screen.getByText("Loading the history…")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Board history" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Platform" })).toBeInTheDocument();
    // A number not known is not shown as 0.
    expect(screen.queryByText(/records? ·/)).not.toBeInTheDocument();

    answers.release();
    expect(await screen.findByText(/^1 record ·/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Checkout/ })).toBeInTheDocument();
    expect(screen.queryByText("Loading the history…")).not.toBeInTheDocument();
  });

  it("opens a record's dialog with a placeholder and no description until the record has come", async () => {
    server.use(
      http.get(apiPath("/boards/:boardId"), () => ok(board("board-1", "Platform"))),
      http.get(apiPath("/boards/:boardId/history"), () =>
        ok([RECORD], { total: 1, limit: 100, offset: 0, has_more: false }),
      ),
    );
    const answers = holdGet("/boards/:boardId/history/:historyId", {
      ...RECORD,
      envelope: {},
      artifacts: [],
    });
    const { user } = renderAt(
      "/boards/board-1/history",
      "/boards/:boardId/history",
      <HistoryPage />,
    );
    await user.click(await screen.findByRole("button", { name: /Checkout/ }));

    const pending = await screen.findByRole("dialog", { name: "History record" });
    await waitFor(() => expect(answers.holding()).toBe(1));
    expect(within(pending).getByText("Loading the record…")).toBeInTheDocument();
    expect(pending).not.toHaveAccessibleDescription();

    answers.release();
    const dialog = await screen.findByRole("dialog", { name: "Checkout" });
    expect(dialog).toHaveAccessibleDescription(
      "Read-only snapshot captured when the Loop was completed.",
    );
    expect(within(dialog).getByText("CH001")).toBeInTheDocument();
  });
});
