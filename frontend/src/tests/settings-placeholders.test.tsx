import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { emptyAgentForm } from "@/features/settings/agentForm";
import { AgentIdentityFields } from "@/features/settings/AgentIdentityFields";
import { InteractionAccessCard } from "@/features/settings/InteractionAccessCard";
import { SettingsPage } from "@/features/settings/SettingsPage";
import { useRoleTemplates } from "@/lib/queries";
import type { ApiMeta, RoleTemplate } from "@/lib/types";
import { ThemeProvider } from "@/themes/ThemeProvider";
import { apiPath, failure, ok } from "./msw/envelope";
import { heldAnswers } from "./msw/held";
import { ATTACHMENT_RULES } from "./msw/meta";
import { server } from "./msw/server";
import { memberSession } from "./msw/session";
import { ADMIN, authFor } from "./renderLogPage";

/** An installation whose defaults differ from the fallbacks the form had before /meta answered. */
const META: ApiMeta = {
  api_version: "v1",
  scopes: [],
  token_scopes: ["boards:read", "cards:read", "cards:write"],
  member_token_scopes: ["boards:read", "cards:read", "cards:write"],
  member_token_limits: { live: 5, default_days: 7, max_days: 60 },
  can_issue_tokens: true,
  editor_decisions: false,
  attachments: ATTACHMENT_RULES,
  features: {},
  bootstrap_password_file_present: true,
};

const BANNER = /generated administrator password is still stored/;

function client() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
}

/** Answers /meta only once the test releases it. */
function heldMeta() {
  const answers = heldAnswers();
  server.use(
    http.get(apiPath("/meta"), async () => {
      await answers.wait();
      return ok(META);
    }),
  );
  return answers;
}

describe("the Settings page on a cold load", () => {
  it("draws one placeholder until every card can draw, then the banner with the cards", async () => {
    server.use(
      ...memberSession().handlers,
      http.get(apiPath("/users"), () => ok([])),
      http.get(apiPath("/credentials"), () => ok([])),
    );
    const answers = heldMeta();
    const { container } = render(
      <QueryClientProvider client={client()}>
        <AuthContext.Provider value={authFor(ADMIN)}>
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

    await waitFor(() => {
      expect(answers.holding()).toBe(1);
    });
    expect(container.querySelectorAll('[aria-busy="true"]')).toHaveLength(1);
    expect(screen.getByText("Loading your settings…")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Work instructions" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New access key" })).not.toBeInTheDocument();
    expect(screen.queryByText(BANNER)).not.toBeInTheDocument();

    answers.release();
    // The banner is there when the cards first are, so it never pushes them down.
    await screen.findByRole("heading", { name: "Work instructions" });
    const banner = screen.getByText(BANNER);
    const appearance = screen.getByRole("heading", { name: "Appearance" });
    expect(banner.compareDocumentPosition(appearance)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(container.querySelector('[aria-busy="true"]')).not.toBeInTheDocument();
  });
});

describe("the form for a new access opened before /meta has answered", () => {
  it("waits for the answer and then starts from the installation's defaults", async () => {
    const sent: unknown[] = [];
    server.use(
      http.get(apiPath("/credentials/mine"), () => ok([])),
      http.post(apiPath("/credentials"), async ({ request }) => {
        sent.push(await request.json());
        return failure(422, "not_now", "Not now");
      }),
    );
    const answers = heldMeta();
    render(
      <QueryClientProvider client={client()}>
        <ToastProvider>
          <InteractionAccessCard isAdmin={false} currentUserId="user-1" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    const user = userEvent.setup();
    await waitFor(() => {
      expect(answers.holding()).toBe(1);
    });

    await user.click(screen.getByRole("button", { name: "New access key" }));
    const dialog = screen.getByRole("dialog", { name: "New interaction agent access" });
    expect(within(dialog).getByText("Loading the rights you can give…")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Create access" })).toBeNull();
    expect(within(dialog).queryByLabelText("Expires in days")).toBeNull();

    answers.release();
    const expiry = await within(dialog).findByLabelText("Expires in days");
    expect(expiry).toHaveValue(7);
    expect(expiry).toHaveAccessibleDescription(
      "Your access expires after 7 days by default and never lasts longer than 60.",
    );
    expect(within(dialog).getByRole("checkbox", { name: "boards:read" })).toBeChecked();
    expect(within(dialog).getByRole("checkbox", { name: "cards:read" })).toBeChecked();
    expect(within(dialog).getByRole("checkbox", { name: "cards:write" })).toBeChecked();

    await user.type(within(dialog).getByLabelText("Agent name"), "laptop");
    await user.click(within(dialog).getByRole("button", { name: "Create access" }));
    await waitFor(() => {
      expect(sent).toEqual([
        {
          name: "laptop",
          scopes: ["boards:read", "cards:read", "cards:write"],
          expires_in_days: 7,
        },
      ]);
    });
  });
});

const ROLE: RoleTemplate = {
  id: "role-2",
  name: "Reviewer",
  description: "",
  system_prompt: "Review.",
  built_in: true,
  builtin_key: "reviewer",
  scope: "board",
  customized: false,
  agent_count: 1,
  created_at: "2026-11-01T09:00:00Z",
  updated_at: "2026-11-01T09:00:00Z",
};

/** The identity fields as the agent editor gives them: the roles from the same query. */
function IdentityFields() {
  const roles = useRoleTemplates();
  const form = { ...emptyAgentForm(false), name: "Rita", roleTemplateId: ROLE.id };
  return (
    <AgentIdentityFields
      form={form}
      onChange={() => undefined}
      roles={roles.data ?? []}
      refused={new Map()}
    />
  );
}

describe("the role of a stored agent before the roles have answered", () => {
  it("shows no other role in the meantime, then the agent's own", async () => {
    const answers = heldAnswers();
    server.use(
      http.get(apiPath("/role-templates"), async () => {
        await answers.wait();
        return ok([ROLE]);
      }),
    );
    render(
      <QueryClientProvider client={client()}>
        <ToastProvider>
          <IdentityFields />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => {
      expect(answers.holding()).toBe(1);
    });
    expect(screen.queryByRole("combobox", { name: /Role template/ })).toBeNull();
    expect(screen.getByText("Loading the role templates…")).toBeInTheDocument();

    answers.release();
    const role = await screen.findByRole("combobox", { name: /Role template/ });
    expect(role).toHaveValue(ROLE.id);
    expect(within(role).getByRole("option", { selected: true })).toHaveTextContent("Reviewer");
  });
});
