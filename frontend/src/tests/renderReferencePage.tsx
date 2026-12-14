import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { ReferenceMaterialPage } from "@/features/reference/ReferenceMaterialPage";
import type { Board, ReferenceRevision } from "@/lib/types";
import { board } from "./msw/boards";
import { apiPath, ok } from "./msw/envelope";
import { referenceHandlers } from "./msw/reference";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";

const AUTH = {
  actor: MEMBER,
  loading: false,
  login: () => Promise.resolve(MEMBER),
  logout: () => Promise.resolve(),
  refresh: () => Promise.resolve(MEMBER),
  addressForgotten: false,
  signOutLocally: () => undefined,
};

/**
 * The reference material page of board-1 ("Platform", `boardExtra` replacing any field) for a
 * signed-in person, over a server that keeps the material as `referenceHandlers` does; it waits
 * until the material has answered.
 */
export async function renderReferencePage(
  material: { current?: ReferenceRevision | null; pending?: ReferenceRevision | null } = {},
  boardExtra: Partial<Board> = {},
) {
  const reference = referenceHandlers(material);
  server.use(
    http.get(apiPath("/boards/:boardId"), () => ok(board("board-1", "Platform", boardExtra))),
    ...reference.handlers,
  );
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={AUTH}>
        <ToastProvider>
          <MemoryRouter initialEntries={["/boards/board-1/reference"]}>
            <Routes>
              <Route path="/boards/:boardId/reference" element={<ReferenceMaterialPage />} />
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
  await screen.findByRole("heading", { level: 2, name: "Current text" });
  return { user: userEvent.setup(), state: reference.state };
}
