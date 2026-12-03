import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, type HttpHandler } from "msw";
import { describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { LoopAgentsDialog } from "@/features/loops/LoopAgentsDialog";
import type { Agent, LoopAgentPreferences } from "@/lib/types";
import { isRecord } from "./msw/cards";
import { apiPath, failure, ok } from "./msw/envelope";
import { heldAnswers } from "./msw/held";
import { BOARD_ID, LOOP, LOOP_ID, LOOP_PATH, NOW } from "./msw/loops";
import { server } from "./msw/server";

function agent(id: string, name: string): Agent {
  return {
    id,
    name,
    description: "",
    role_template_id: null,
    role_template_name: null,
    role_template_scope: "board",
    role_template_updated_at: null,
    has_role_override: false,
    connection_type: "openai_compatible",
    base_url: "http://localhost:8083/v1",
    model: null,
    has_api_key: false,
    api_key_hint: null,
    temperature: null,
    max_output_tokens: null,
    timeout_seconds: 60,
    enabled: true,
    last_test_status: null,
    last_test_message: null,
    last_tested_at: null,
    supports_tools: false,
    created_at: NOW,
    updated_at: NOW,
  };
}

const AGENTS = [agent("agent-1", "Ada"), agent("agent-2", "Brian"), agent("agent-3", "Cleo")];

/**
 * The dialog over a server that keeps the Loop's choices in `state.stored`, merges each PUT into
 * them as the server does (a purpose left out keeps its value), and answers `state.refusal`
 * instead while it is set. `state.puts` is every body sent, `state.reads` every read of the choices.
 * `later` answers before these, installed after them (a read held back).
 */
function renderDialog(later: readonly HttpHandler[] = []) {
  const state = {
    stored: {
      loop_id: LOOP_ID,
      analysis_agent_id: "agent-1",
      roadmap_agent_id: null,
      qa_agent_id: null,
    } as LoopAgentPreferences,
    puts: [] as unknown[],
    reads: 0,
    refusal: null as Response | null,
  };
  server.use(
    http.get(apiPath(`/boards/${BOARD_ID}`), () =>
      ok({ id: BOARD_ID, name: "Platform", agent_ids: [], repository_ids: [] }),
    ),
    http.get(apiPath("/agents"), () => ok(AGENTS)),
    http.get(apiPath(`${LOOP_PATH}/agents`), () => {
      state.reads += 1;
      return ok(state.stored);
    }),
    http.put(apiPath(`${LOOP_PATH}/agents`), async ({ request }) => {
      const body: unknown = await request.json();
      state.puts.push(body);
      if (state.refusal) return state.refusal;
      if (isRecord(body)) state.stored = { ...state.stored, ...body };
      return ok(state.stored);
    }),
  );
  server.use(...later);
  const onClose = vi.fn();
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <LoopAgentsDialog boardId={BOARD_ID} loop={LOOP} open onClose={onClose} />
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { state, onClose, user: userEvent.setup() };
}

async function loaded(label: string, value: string) {
  // The choices are drawn once the stored ones, the board and the agents have answered.
  const select = await screen.findByRole("combobox", { name: label });
  await waitFor(() => expect(select).toHaveValue(value));
  return select;
}

describe("the Loop's agents dialog", () => {
  it("sends only the choice the person changed, so another changed meanwhile stays", async () => {
    const { state, onClose, user } = renderDialog();
    await loaded("Analysis", "agent-1");
    await screen.findAllByRole("option", { name: "Cleo" });
    // Somebody else chooses another analysis agent while this dialog is open.
    state.stored = { ...state.stored, analysis_agent_id: "agent-2" };
    await user.selectOptions(screen.getByRole("combobox", { name: "QA instructions" }), "agent-3");
    await user.click(screen.getByRole("button", { name: "Save agents" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(state.puts).toEqual([{ qa_agent_id: "agent-3" }]);
    expect(state.stored).toMatchObject({ analysis_agent_id: "agent-2", qa_agent_id: "agent-3" });
  });

  it("sends a choice put back to Board default as null, and nothing when nothing changed", async () => {
    const { state, onClose, user } = renderDialog();
    const analysis = await loaded("Analysis", "agent-1");
    await screen.findAllByRole("option", { name: "Cleo" });
    await user.selectOptions(analysis, "");
    await user.selectOptions(screen.getByRole("combobox", { name: "RoadMap" }), "agent-2");
    await user.selectOptions(screen.getByRole("combobox", { name: "RoadMap" }), "");
    await user.click(screen.getByRole("button", { name: "Save agents" }));
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(state.puts).toEqual([{ analysis_agent_id: null }]);
  });

  it("shows a refusal, reads the choices again and keeps the person's own change", async () => {
    const { state, onClose, user } = renderDialog();
    await loaded("Analysis", "agent-1");
    await screen.findAllByRole("option", { name: "Cleo" });
    state.refusal = failure(422, "agent_not_on_board", "That agent does not work on this board", {
      purpose: "qa",
      agent_id: "agent-3",
    });
    state.stored = { ...state.stored, analysis_agent_id: "agent-2" };
    const readsBefore = state.reads;
    await user.selectOptions(screen.getByRole("combobox", { name: "QA instructions" }), "agent-3");
    await user.click(screen.getByRole("button", { name: "Save agents" }));
    expect(await screen.findByText("Could not save the Loop agents")).toBeInTheDocument();
    expect(screen.getByText("That agent does not work on this board")).toBeInTheDocument();
    await waitFor(() => expect(state.reads).toBeGreaterThan(readsBefore));
    // What somebody else saved meanwhile shows; the person's unsaved choice is still there.
    await loaded("Analysis", "agent-2");
    expect(screen.getByRole("combobox", { name: "QA instructions" })).toHaveValue("agent-3");
    expect(onClose).not.toHaveBeenCalled();
  });

  it("offers no choice and no Save until the stored choices have come, then shows them", async () => {
    const answers = heldAnswers();
    const { state, user } = renderDialog([
      http.get(apiPath(`${LOOP_PATH}/agents`), async () => {
        await answers.wait();
        state.reads += 1;
        return ok(state.stored);
      }),
    ]);

    await waitFor(() => expect(answers.holding()).toBe(1));
    expect(screen.getByText("Loading the Loop's agent choices…")).toBeInTheDocument();
    // "Board default" would stand in for the stored Ada, and Save would send it.
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("button", { name: "Save agents" })).toBeNull();

    answers.release();
    await loaded("Analysis", "agent-1");
    await user.selectOptions(screen.getByRole("combobox", { name: "RoadMap" }), "agent-2");
    await user.click(screen.getByRole("button", { name: "Save agents" }));
    await waitFor(() => expect(state.puts).toEqual([{ roadmap_agent_id: "agent-2" }]));
  });

  it("holds Save and says why when the stored choices could not be read", async () => {
    const { state, user } = renderDialog([
      http.get(apiPath(`${LOOP_PATH}/agents`), () =>
        failure(500, "internal_error", "The choices could not be read"),
      ),
    ]);

    const save = await screen.findByRole("button", { name: "Save agents" });
    expect(save).toHaveAttribute("aria-disabled", "true");
    expect(save).toHaveAccessibleDescription("The choices could not be read");
    await user.click(save);
    expect(state.puts).toEqual([]);
  });
});
