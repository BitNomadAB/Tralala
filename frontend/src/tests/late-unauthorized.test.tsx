import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { useAuth } from "@/features/auth/useAuth";
import { api } from "@/lib/api";
import { apiPath, failure } from "./msw/envelope";
import { server } from "./msw/server";
import { MEMBER_PASSWORD, memberSession } from "./msw/session";

/**
 * The session as the app holds it, with the buttons that sign in and out and send a request; each
 * request sent goes into `sent`, settled once its answer has been read.
 */
function Session({ sent }: { sent: Promise<unknown>[] }) {
  const { actor, loading, login, logout } = useAuth();
  if (loading) return <p>Loading session</p>;
  return (
    <>
      <p>{actor ? `Signed in as ${actor.name}` : "Signed out"}</p>
      <button type="button" onClick={() => void login("ada", MEMBER_PASSWORD)}>
        Sign in
      </button>
      <button type="button" onClick={() => void logout()}>
        Sign out
      </button>
      <button type="button" onClick={() => sent.push(api.listBoards().catch(() => undefined))}>
        Read the boards
      </button>
    </>
  );
}

/**
 * The member's session over a server that holds each read of the boards until the test answers it,
 * and then answers it with a 401, as it does for a session that has ended.
 */
function renderSession() {
  const held = { arrived: 0, answer: [] as (() => void)[] };
  const sent: Promise<unknown>[] = [];
  server.use(
    http.get(apiPath("/boards"), async () => {
      held.arrived += 1;
      await new Promise<void>((resolve) => {
        held.answer.push(resolve);
      });
      return failure(401, "unauthorized", "Authentication required");
    }),
    ...memberSession().handlers,
  );
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <AuthProvider>
        <Session sent={sent} />
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { held, sent, user: userEvent.setup() };
}

describe("a 401 belongs to the sign-in its request was sent under", () => {
  it("does not sign out the next sign-in when a request of an earlier one is refused late", async () => {
    const { held, sent, user } = renderSession();
    expect(await screen.findByText("Signed in as Ada Member")).toBeInTheDocument();

    // A request leaves under the first sign-in and is still on its way when the person signs out
    // and in again.
    await user.click(screen.getByRole("button", { name: "Read the boards" }));
    await waitFor(() => expect(held.arrived).toBe(1));
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByText("Signed out")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Signed in as Ada Member")).toBeInTheDocument();

    // The server refuses it now, as it does every request of a session that has ended.
    await act(async () => {
      held.answer[0]?.();
      await sent[0];
      // The query cache tells its observers on the next task.
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(screen.getByText("Signed in as Ada Member")).toBeInTheDocument();

    // A request of the session in force that is refused still ends it.
    await user.click(screen.getByRole("button", { name: "Read the boards" }));
    await waitFor(() => expect(held.arrived).toBe(2));
    held.answer[1]?.();
    expect(await screen.findByText("Signed out")).toBeInTheDocument();
  });
});
