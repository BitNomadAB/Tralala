import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { SettingsPage } from "@/features/settings/SettingsPage";
import { WorkInstructionsCard } from "@/features/settings/WorkInstructionsCard";
import type { SavedWorkInstruction } from "@/lib/types";
import { ThemeProvider } from "@/themes/ThemeProvider";
import { apiPath, failure, ok } from "./msw/envelope";
import { server } from "./msw/server";
import { MEMBER, memberSession } from "./msw/session";
import { savedInstruction, workInstructionHandlers } from "./msw/workInstructions";
import { authFor } from "./renderLogPage";

const FIRST = savedInstruction(1, {
  name: "Branch only",
  text: "Commit on a branch, nothing more.",
});
const SECOND = savedInstruction(2, {
  name: "Merge and push",
  text: "Merge to master and push it.",
});

/** The card alone over `saved`, with the toasts. */
async function renderCard(saved: SavedWorkInstruction[] = [FIRST, SECOND]) {
  const instructions = workInstructionHandlers({ saved });
  server.use(...instructions.handlers);
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <WorkInstructionsCard />
      </ToastProvider>
    </QueryClientProvider>,
  );
  await screen.findByText(`${saved.length} of 20 saved.`);
  return { state: instructions.state, user: userEvent.setup() };
}

/** The names the list shows, in its order. */
function names(): string[] {
  const list = screen.getByRole("list", { name: "Work instructions" });
  return within(list)
    .getAllByRole("listitem")
    .map((item) => item.querySelector("p")?.textContent ?? "");
}

describe("the Work instructions card under Settings", () => {
  it("lists the person's own by name with their text", async () => {
    await renderCard([SECOND, FIRST]);
    expect(names()).toEqual(["Branch only", "Merge and push"]);
    expect(screen.getByText(FIRST.text)).toBeInTheDocument();
    expect(screen.getByText(/A Loop takes a copy when you choose one/)).toBeInTheDocument();
  });

  it("adds one in a dialog", async () => {
    const { state, user } = await renderCard();
    await user.click(screen.getByRole("button", { name: "Add instruction" }));
    const dialog = screen.getByRole("dialog", { name: "New work instruction" });
    await user.type(within(dialog).getByLabelText("Name"), "Deploy to staging");
    await user.type(within(dialog).getByLabelText("Instruction"), "Merge, push and deploy.");
    await user.click(within(dialog).getByRole("button", { name: "Save instruction" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(names()).toEqual(["Branch only", "Deploy to staging", "Merge and push"]);
    expect(state.savedWrites).toEqual(["POST Deploy to staging"]);
    expect(await screen.findByText("Work instruction saved")).toBeInTheDocument();
  });

  it("shows a taken name by the name and keeps the dialog open", async () => {
    const { user } = await renderCard();
    await user.click(screen.getByRole("button", { name: "Add instruction" }));
    const dialog = screen.getByRole("dialog", { name: "New work instruction" });
    const name = within(dialog).getByLabelText("Name");
    await user.type(name, "Branch only");
    await user.type(within(dialog).getByLabelText("Instruction"), "Another text.");
    await user.click(within(dialog).getByRole("button", { name: "Save instruction" }));
    await waitFor(() =>
      expect(name).toHaveAccessibleDescription(
        expect.stringContaining("You already have a work instruction with this name."),
      ),
    );
    expect(name).toHaveAttribute("aria-invalid", "true");
    expect(name).toHaveFocus();
  });

  it("edits one", async () => {
    const { state, user } = await renderCard();
    await user.click(screen.getByRole("button", { name: "Edit Branch only" }));
    const dialog = screen.getByRole("dialog", { name: "Edit work instruction" });
    expect(within(dialog).getByLabelText("Name")).toHaveValue("Branch only");
    const text = within(dialog).getByLabelText("Instruction");
    await user.clear(text);
    await user.type(text, "Commit and push the branch.");
    await user.click(within(dialog).getByRole("button", { name: "Save instruction" }));
    expect(await screen.findByText("Commit and push the branch.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(state.savedWrites).toEqual(["PATCH wi-1"]);
  });

  it("deletes one only after asking", async () => {
    const { state, user } = await renderCard();
    await user.click(screen.getByRole("button", { name: "Delete Branch only" }));
    const dialog = screen.getByRole("dialog", { name: "Delete Branch only?" });
    expect(state.savedWrites).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: "Delete instruction" }));
    await waitFor(() => expect(names()).toEqual(["Merge and push"]));
    expect(state.savedWrites).toEqual(["DELETE wi-1"]);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Edit Merge and push" })).toHaveFocus(),
    );
  });

  it("makes Add unavailable at 20 and says why", async () => {
    const full = Array.from({ length: 20 }, (_, index) => savedInstruction(index + 1));
    const { user } = await renderCard(full);
    const add = screen.getByRole("button", { name: "Add instruction" });
    expect(add).toHaveAttribute("aria-disabled", "true");
    expect(add).toHaveAccessibleDescription("You keep at most 20; delete one to add another.");
    await user.click(add);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("shows the server's limit when it refuses another", async () => {
    const { user } = await renderCard();
    server.use(
      http.post(apiPath("/auth/work-instructions"), () =>
        failure(
          409,
          "work_instruction_limit",
          "You already have 20 work instructions; delete one before saving another",
          { limit: 20, count: 20 },
        ),
      ),
    );
    await user.click(screen.getByRole("button", { name: "Add instruction" }));
    const dialog = screen.getByRole("dialog", { name: "New work instruction" });
    await user.type(within(dialog).getByLabelText("Name"), "One more");
    await user.type(within(dialog).getByLabelText("Instruction"), "A text.");
    await user.click(within(dialog).getByRole("button", { name: "Save instruction" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "You already have 20 work instructions; delete one before saving another",
    );
  });
});

describe("the Settings page", () => {
  it("shows a member their own Work instructions card", async () => {
    server.use(...memberSession().handlers);
    // After the session's handlers, so it answers before their empty list.
    server.use(http.get(apiPath("/auth/work-instructions"), () => ok([FIRST])));
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <AuthContext.Provider value={authFor(MEMBER)}>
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
    expect(
      await screen.findByRole("heading", { name: "Work instructions", level: 2 }),
    ).toBeInTheDocument();
    expect(await screen.findByText(FIRST.text)).toBeInTheDocument();
  });
});
