import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { AuthContext } from "@/features/auth/useAuth";
import { AppearanceCard } from "@/features/settings/AppearanceCard";
import type { Actor, UserPreferences } from "@/lib/types";
import { ThemeProvider } from "@/themes/ThemeProvider";
import { apiPath, ok } from "./msw/envelope";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";

const ACCOUNT: Actor = {
  ...MEMBER,
  preferences: { theme_mode: "dark", theme_kit: "carenomad" },
};

/**
 * `PUT /auth/preferences` as the server answers it: the fields sent are merged into what it
 * holds. Each request waits in `waiting` until the test lets it through, so the test decides
 * when, and in which order, the answers come; `bodies` is every body in the order it arrived.
 */
function preferencesServer() {
  const state = {
    stored: { ...ACCOUNT.preferences } as UserPreferences,
    bodies: [] as Partial<UserPreferences>[],
    waiting: [] as (() => void)[],
  };
  server.use(
    http.put(apiPath("/auth/preferences"), async ({ request }) => {
      const body = (await request.json()) as Partial<UserPreferences>;
      state.bodies.push(body);
      await new Promise<void>((resolve) => state.waiting.push(resolve));
      state.stored = { ...state.stored, ...body };
      return ok(state.stored);
    }),
  );
  return state;
}

function renderAppearance() {
  document.cookie = "tralala_csrf=csrf-theme";
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(["me"], ACCOUNT);
  const auth = {
    actor: ACCOUNT,
    loading: false,
    login: () => Promise.resolve(ACCOUNT),
    logout: () => Promise.resolve(),
    refresh: () => Promise.resolve(ACCOUNT),
    addressForgotten: false,
    signOutLocally: () => undefined,
  };
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={auth}>
        <ThemeProvider>
          <AppearanceCard />
        </ThemeProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
  return { queryClient, user: userEvent.setup() };
}

describe("saving the appearance", () => {
  it("sends only the field that changed, and keeps both in the account it shows", async () => {
    const state = preferencesServer();
    const { queryClient, user } = renderAppearance();
    await user.click(screen.getByRole("radio", { name: /^MatchMap/ }));
    await waitFor(() => expect(state.bodies).toEqual([{ theme_kit: "matchmap" }]));
    state.waiting.shift()?.();
    await user.click(screen.getByRole("radio", { name: /^Light/ }));
    await waitFor(() =>
      expect(state.bodies).toEqual([{ theme_kit: "matchmap" }, { theme_mode: "light" }]),
    );
    state.waiting.shift()?.();
    expect(queryClient.getQueryData<Actor>(["me"])?.preferences).toEqual({
      theme_mode: "light",
      theme_kit: "matchmap",
    });
    await waitFor(() =>
      expect(state.stored).toEqual({ theme_mode: "light", theme_kit: "matchmap" }),
    );
  });

  it("keeps every quick choice when the answers are slow, one save at a time in order", async () => {
    const state = preferencesServer();
    const { user } = renderAppearance();
    await user.click(screen.getByRole("radio", { name: /^MatchMap/ }));
    await user.click(screen.getByRole("radio", { name: /^Light/ }));
    await user.click(screen.getByRole("radio", { name: /^Classic/ }));
    expect(document.documentElement).toHaveAttribute("data-theme-kit", "classic");
    expect(document.documentElement).toHaveAttribute("data-theme", "light");
    // The first save is on its way; the other two wait for its answer.
    await waitFor(() => expect(state.bodies).toHaveLength(1));
    // Let the newest request through first each time, the order a busy server might answer in.
    await waitFor(() => {
      while (state.waiting.length > 0) state.waiting.pop()?.();
      expect(state.bodies).toHaveLength(3);
    });
    await waitFor(() => {
      while (state.waiting.length > 0) state.waiting.pop()?.();
      expect(state.stored).toEqual({ theme_mode: "light", theme_kit: "classic" });
    });
    expect(state.bodies).toEqual([
      { theme_kit: "matchmap" },
      { theme_mode: "light" },
      { theme_kit: "classic" },
    ]);
  });
});
