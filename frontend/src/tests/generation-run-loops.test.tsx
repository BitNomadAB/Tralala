import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { LoopPage } from "@/features/loops/LoopPage";
import { summary } from "./msw/boards";
import { apiPath, ok, requestPath } from "./msw/envelope";
import { BOARD_ID, DOCUMENTS, generationRun, LOOP, LOOP_ID } from "./msw/loops";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";
import { DEFAULT_STOP_LIST } from "./msw/stops";
import { DEFAULT_INSTRUCTION } from "./msw/workInstructionDefault";

const OTHER_ID = "loop-2";
const OTHER_NAME = "Backup retention";
/** What the Plan tab says while a run writes the analysis. */
const BUSY = /The analysis shows here when it is ready/;
const analysisOf = (id: string) => `/boards/${BOARD_ID}/loops/${id}?tab=plan&doc=analysis`;

/**
 * Two Loops of the board with nothing generated yet. An analysis started on the first stays on its
 * generating step; `requests` is every request sent, as "METHOD /path".
 */
function twoLoops() {
  const requests: string[] = [];
  const loops = {
    [LOOP_ID]: LOOP,
    [OTHER_ID]: { ...LOOP, id: OTHER_ID, key: "BAK-1", name: OTHER_NAME },
  };
  const loopOf = (id: unknown) => (id === OTHER_ID ? loops[OTHER_ID] : loops[LOOP_ID]);
  const started: string[] = [];
  const path = (rest: string) => apiPath(`/boards/${BOARD_ID}/loops/:loopId${rest}`);
  server.use(
    // Answers nothing, so MSW moves on to the next handler: this one only records the request.
    http.all(apiPath("/*"), ({ request }) => {
      requests.push(`${request.method} ${requestPath(request)}`);
    }),
    http.get(apiPath(`/boards/${BOARD_ID}`), () =>
      ok({ id: BOARD_ID, name: "Platform", status: "active", agent_ids: [], repository_ids: [] }),
    ),
    http.get(apiPath("/agents"), () => ok([])),
    http.get(apiPath("/auth/work-instructions"), () => ok([])),
    http.get(apiPath(`/boards/${BOARD_ID}/loop-summaries`), () =>
      ok({
        board_id: BOARD_ID,
        loops: [summary(LOOP_ID, LOOP.name), summary(OTHER_ID, OTHER_NAME)],
        count: 2,
      }),
    ),
    http.get(path(""), ({ params }) => ok(loopOf(params.loopId))),
    http.get(path("/lists"), () => ok([])),
    // The Loop page waits for its readiness with the Loop, for the header's human tasks.
    http.get(path("/readiness"), ({ params }) =>
      ok({
        loop_id: params.loopId,
        stage: "draft",
        execution_allowed: false,
        blocked_reason: null,
        items: [],
        phases: [],
        unplanned: [],
        open_delivery: [],
      }),
    ),
    http.get(path("/cards"), () => ok([])),
    http.get(path("/notes"), () => ok({ notes: [], count: 0 })),
    http.get(path("/documents"), ({ params }) =>
      ok({ loop_id: params.loopId, loop_version: 1, documents: DOCUMENTS, approvals: {} }),
    ),
    http.get(path("/agents"), ({ params }) =>
      ok({
        loop_id: params.loopId,
        analysis_agent_id: null,
        roadmap_agent_id: null,
        qa_agent_id: null,
      }),
    ),
    http.get(path("/stops"), () => ok(DEFAULT_STOP_LIST)),
    http.get(path("/work-instruction"), () => ok(DEFAULT_INSTRUCTION)),
    // Only the first Loop has a run, once it was started there.
    http.get(path("/generation-runs"), ({ params }) =>
      ok(
        params.loopId === LOOP_ID && started.length > 0
          ? [generationRun("running", "generating")]
          : [],
      ),
    ),
    http.post(path("/generation-runs"), ({ params }) => {
      started.push(String(params.loopId));
      return ok(generationRun("queued", null));
    }),
    http.get(path("/generation-runs/:runId"), () => ok(generationRun("running", "generating"))),
  );
  return { requests, started };
}

/** The browser's Back and Forward. */
function History() {
  const navigate = useNavigate();
  return (
    <nav aria-label="History">
      <button type="button" onClick={() => void navigate(-1)}>
        Back
      </button>
      <button type="button" onClick={() => void navigate(1)}>
        Forward
      </button>
    </nav>
  );
}

/**
 * The second Loop's analysis, with the first Loop's next in the history: Forward opens it, and Back
 * then returns to the second, which shows at once from the cache.
 */
function renderLoops() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const auth = {
    actor: MEMBER,
    loading: false,
    login: () => Promise.resolve(MEMBER),
    logout: () => Promise.resolve(),
    refresh: () => Promise.resolve(MEMBER),
    addressForgotten: false,
    signOutLocally: () => undefined,
  };
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={auth}>
        <ToastProvider>
          <MemoryRouter
            initialEntries={[analysisOf(OTHER_ID), analysisOf(LOOP_ID)]}
            initialIndex={0}
          >
            <History />
            <Routes>
              <Route path="/boards/:boardId/loops/:loopId" element={<LoopPage />} />
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("a followed run stays with its Loop", () => {
  it("does not hold Generate on another Loop reached with Back and Forward", async () => {
    const { requests, started } = twoLoops();
    const user = userEvent.setup();
    renderLoops();
    // The second Loop is seen first, so it is cached and shows at once when Back returns to it.
    await screen.findByRole("heading", { level: 1, name: OTHER_NAME });
    await screen.findByRole("button", { name: "Generate analysis" });
    await user.click(screen.getByRole("button", { name: "Forward" }));
    await screen.findByRole("heading", { level: 1, name: LOOP.name });
    await user.click(await screen.findByRole("button", { name: "Generate analysis" }));
    expect(await screen.findByRole("button", { name: /Generating…/ })).toHaveAttribute(
      "aria-disabled",
      "true",
    );

    await user.click(screen.getByRole("button", { name: "Back" }));
    await screen.findByRole("heading", { level: 1, name: OTHER_NAME });
    const generate = await screen.findByRole("button", { name: "Generate analysis" });
    expect(generate).not.toHaveAttribute("aria-disabled");
    expect(screen.queryByRole("button", { name: /Generating…/ })).not.toBeInTheDocument();
    expect(screen.queryByText(BUSY)).not.toBeInTheDocument();
    // The run of the first Loop is not asked for under the second.
    expect(requests).not.toContain(
      `GET /boards/${BOARD_ID}/loops/${OTHER_ID}/generation-runs/run-1`,
    );

    // Generate there starts a run of the second Loop.
    await user.click(generate);
    expect(await screen.findByRole("button", { name: /Generating…/ })).toBeInTheDocument();
    expect(started).toEqual([LOOP_ID, OTHER_ID]);

    // Forward, the first Loop shows that its analysis is being written, read from its own runs.
    await user.click(screen.getByRole("button", { name: "Forward" }));
    await screen.findByRole("heading", { level: 1, name: LOOP.name });
    expect(await screen.findByText(BUSY)).toBeInTheDocument();
  });
});
