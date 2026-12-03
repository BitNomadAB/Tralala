import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { LoopNotesPanel } from "@/features/loops/LoopNotesPanel";
import { keys } from "@/lib/queries";
import type { Agent, DocumentKind, GenerationRun, LoopDocument } from "@/lib/types";
import { isRecord } from "./msw/cards";
import { apiPath, ok } from "./msw/envelope";
import { heldAnswers, type HeldAnswers } from "./msw/held";
import {
  BOARD_ID,
  DOCUMENTS,
  emptyDocument,
  generationRun,
  LOOP,
  LOOP_ID,
  LOOP_PATH,
  NOW,
  planningDialogHandlers,
} from "./msw/loops";
import { server } from "./msw/server";
import { renderDocuments } from "./renderDocuments";

const BRIEF = "Idle sessions can end by themselves.";

/** A document at its first revision holding `content`. */
function written(kind: DocumentKind, content: string): LoopDocument {
  return {
    ...emptyDocument(kind),
    state: "ready_for_review",
    current_revision_id: `${kind}-rev-1`,
    current_revision_number: 1,
    current_created_at: NOW,
    current_content: content,
  };
}

/** Info and both versions of the analysis, written and waiting for a review. */
const ANALYSED: Record<DocumentKind, LoopDocument> = {
  ...DOCUMENTS,
  info: written("info", "Expire idle sessions."),
  analysis_ai: written("analysis_ai", "Sessions never time out today."),
  analysis: written("analysis", BRIEF),
};

const ADA: Agent = {
  id: "agent-ada",
  name: "Ada",
  description: "",
  role_template_id: null,
  role_template_name: null,
  role_template_scope: "board",
  role_template_updated_at: null,
  has_role_override: false,
  connection_type: "openai_compatible",
  base_url: "http://models.local/v1",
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

type Held = "documents" | "runs" | "agents";

/**
 * The Plan tab's documents over the analysed Loop, with the answer to `held` kept back until the
 * test releases it and `runs` as the runs list. Every review the panel sends is kept in `reviews`.
 */
function openPlan(held: Held, runs: GenerationRun[] = []) {
  const answers = heldAnswers();
  const reviews: Record<string, unknown>[] = [];
  const holding = async (which: Held) => {
    if (which === held) await answers.wait();
  };
  server.use(...planningDialogHandlers(runs).handlers);
  server.use(
    http.get(apiPath(`${LOOP_PATH}/documents`), async () => {
      await holding("documents");
      return ok({ loop_id: LOOP_ID, loop_version: 1, documents: ANALYSED, approvals: {} });
    }),
    http.get(apiPath(`${LOOP_PATH}/generation-runs`), async () => {
      await holding("runs");
      return ok(runs);
    }),
    http.get(apiPath("/agents"), async () => {
      await holding("agents");
      return ok([ADA]);
    }),
    http.get(apiPath(`${LOOP_PATH}/agents`), () =>
      ok({
        loop_id: LOOP_ID,
        analysis_agent_id: ADA.id,
        roadmap_agent_id: null,
        qa_agent_id: null,
      }),
    ),
    http.get(apiPath(`${LOOP_PATH}/generation-runs/run-1`), () => ok(runs[0])),
    http.post(apiPath(`${LOOP_PATH}/reviews/analysis`), async ({ request }) => {
      const body: unknown = await request.json();
      if (isRecord(body)) reviews.push(body);
      return ok({});
    }),
  );
  return { answers, reviews, user: userEvent.setup() };
}

/** Waits until the held request is being held, so the view stands as it does before it answers. */
async function whileHeld(answers: HeldAnswers) {
  await waitFor(() => {
    expect(answers.holding()).toBe(1);
  });
}

const button = (name: string) => screen.queryByRole("button", { name });

describe("the Plan tab while what it decides on has not answered", () => {
  it.each(["documents", "runs"] as const)(
    "offers no decision while the %s have not answered, then binds it to the revisions shown",
    async (held) => {
      const { answers, reviews, user } = openPlan(held);
      renderDocuments("analysis");
      await whileHeld(answers);

      expect(button("Request changes")).toBeNull();
      expect(button("Approve analysis")).toBeNull();
      expect(screen.queryByText(BRIEF)).toBeNull();
      expect(screen.getByText("Loading the analysis…")).toBeInTheDocument();

      answers.release();
      const requestChanges = await screen.findByRole("button", { name: "Request changes" });
      // The document and its review come together.
      expect(screen.getByText(BRIEF)).toBeInTheDocument();
      expect(button("Approve analysis")).toBeInTheDocument();
      expect(screen.queryByText("Loading the analysis…")).toBeNull();

      await user.click(requestChanges);
      await waitFor(() => {
        expect(reviews).toHaveLength(1);
      });
      expect(reviews[0]).toMatchObject({
        decision: "changes_requested",
        revisions: {
          info: "info-rev-1",
          analysis_ai: "analysis_ai-rev-1",
          analysis: "analysis-rev-1",
        },
      });
    },
  );

  it("shows the lock, never the document first, when a run is in flight as the page opens", async () => {
    const { answers } = openPlan("runs", [generationRun("running", "generating")]);
    const queryClient = renderDocuments("analysis");
    await whileHeld(answers);
    await waitFor(() => {
      expect(queryClient.getQueryData(keys.loopDocuments(BOARD_ID, LOOP_ID))).toBeDefined();
    });
    // The documents are in, but whether a run is writing them is not known yet.
    expect(screen.queryByText(BRIEF)).toBeNull();

    answers.release();
    expect(await screen.findByText("Generating the AI-based analysis…")).toBeInTheDocument();
    expect(screen.queryByText(BRIEF)).toBeNull();
    expect(button("Request changes")).toBeNull();
  });

  it("shows no default agent while the agents load, then the Loop's own choice", async () => {
    const { answers } = openPlan("agents");
    renderDocuments("analysis");
    await whileHeld(answers);

    expect(screen.queryByRole("combobox", { name: "Generation agent" })).toBeNull();
    expect(button("Generate analysis")).toBeNull();

    answers.release();
    const choice = await screen.findByRole("combobox", { name: "Generation agent" });
    expect(choice).toHaveDisplayValue("Default (Ada)");
    expect(button("Generate analysis")).toBeInTheDocument();
  });

  it("offers Save Info only once the runs list can say whether a run is in flight", async () => {
    const { answers, user } = openPlan("runs", [generationRun("running", "generating")]);
    renderDocuments("info");
    await whileHeld(answers);

    expect(button("Save as new revision")).toBeNull();
    expect(screen.queryByRole("textbox", { name: "Write or revise Info" })).toBeNull();
    expect(screen.getByText("Loading Info…")).toBeInTheDocument();

    answers.release();
    const field = await screen.findByRole("textbox", { name: "Write or revise Info" });
    await user.type(field, " Within 30 min.");
    await user.click(screen.getByRole("button", { name: "Save as new revision" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A generation run is in progress; saving now discards its result",
    );
  });
});

describe("the Notes tab while the notes have not answered", () => {
  it("draws the list and the box together once the notes have come", async () => {
    const answers = heldAnswers();
    server.use(
      http.get(apiPath(`${LOOP_PATH}/notes`), async () => {
        await answers.wait();
        return ok({
          notes: [
            {
              id: "n-1",
              loop_id: LOOP_ID,
              author_actor_id: "ada-id",
              author_actor_type: "user",
              author_name: "Ada",
              content: "Baseline taken",
              created_at: NOW,
            },
          ],
          count: 1,
        });
      }),
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ToastProvider>
          <LoopNotesPanel boardId={BOARD_ID} loop={LOOP} readOnly={false} />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await whileHeld(answers);

    expect(screen.queryByRole("textbox", { name: "New note" })).toBeNull();
    expect(screen.queryByText("No notes yet.")).toBeNull();
    expect(screen.getByText("Loading the notes…")).toBeInTheDocument();

    answers.release();
    expect(await screen.findByText("Baseline taken")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "New note" })).toBeInTheDocument();
  });
});
