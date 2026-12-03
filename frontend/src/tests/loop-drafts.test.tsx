import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { LoopPage } from "@/features/loops/LoopPage";
import { summary } from "./msw/boards";
import { apiPath, ok } from "./msw/envelope";
import { BOARD_ID, LOOP, LOOP_ID, planningDialogHandlers } from "./msw/loops";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";

const OTHER_ID = "loop-2";
const OTHER_NAME = "Backup retention";
const notesOf = (id: string) => `/boards/${BOARD_ID}/loops/${id}?tab=notes`;

/**
 * Two Loops of the board, each with no columns and no notes; `posted` is every note written, as
 * "loop id: content".
 */
function twoLoops() {
  const posted: string[] = [];
  const loops = {
    [LOOP_ID]: LOOP,
    [OTHER_ID]: { ...LOOP, id: OTHER_ID, key: "BAK-1", name: OTHER_NAME },
  };
  const loopOf = (id: unknown) => (id === OTHER_ID ? loops[OTHER_ID] : loops[LOOP_ID]);
  const path = (rest: string) => apiPath(`/boards/${BOARD_ID}/loops/:loopId${rest}`);
  server.use(
    http.get(apiPath(`/boards/${BOARD_ID}`), () =>
      ok({ id: BOARD_ID, name: "Platform", status: "active", agent_ids: [], repository_ids: [] }),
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
    http.post(path("/notes"), async ({ params, request }) => {
      const body = (await request.json()) as { content: string };
      posted.push(`${String(params.loopId)}: ${body.content}`);
      return ok({});
    }),
    http.get(apiPath(`/boards/${BOARD_ID}/loop-summaries`), () =>
      ok({
        board_id: BOARD_ID,
        loops: [summary(LOOP_ID, LOOP.name), summary(OTHER_ID, OTHER_NAME)],
        count: 2,
      }),
    ),
    ...planningDialogHandlers().handlers,
  );
  return posted;
}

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
          <MemoryRouter initialEntries={[notesOf(OTHER_ID)]}>
            <nav aria-label="Elsewhere">
              <Link to={notesOf(LOOP_ID)}>The first Loop</Link>
              <Link to={notesOf(OTHER_ID)}>The second Loop</Link>
            </nav>
            <Routes>
              <Route path="/boards/:boardId/loops/:loopId" element={<LoopPage />} />
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("a draft does not follow to another Loop", () => {
  it("on the Loop page, when a link opens another Loop", async () => {
    const posted = twoLoops();
    const user = userEvent.setup();
    renderLoops();
    // The second Loop was seen first, so it is cached and shows at once when it comes back.
    await screen.findByRole("heading", { level: 1, name: OTHER_NAME });
    await user.click(screen.getByRole("link", { name: "The first Loop" }));
    await screen.findByRole("heading", { level: 1, name: LOOP.name });
    await user.type(await screen.findByLabelText("New note"), "Meant for the first Loop");

    await user.click(screen.getByRole("link", { name: "The second Loop" }));
    await screen.findByRole("heading", { level: 1, name: OTHER_NAME });
    expect(await screen.findByLabelText("New note")).toHaveValue("");
    expect(screen.getByRole("button", { name: "Add note" })).toBeDisabled();
    expect(posted).toEqual([]);
  });
});
