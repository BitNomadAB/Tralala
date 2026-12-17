import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { AuthContext } from "@/features/auth/useAuth";
import { AppearanceCard } from "@/features/settings/AppearanceCard";
import { KIT_COLOURS, THEME_KITS } from "@/themes/theme";
import { ThemeProvider } from "@/themes/ThemeProvider";
import { kitToken } from "./kitTokens";

/** index.html's meta, which the browser reads for the colour of its own frame. */
function themeColourMeta(): HTMLMetaElement {
  const meta = document.createElement("meta");
  meta.name = "theme-color";
  meta.content = "#0a1628";
  document.head.append(meta);
  return meta;
}

/** The Appearance card for no account, so a choice is applied and nothing is saved. */
function renderAppearance() {
  localStorage.removeItem("tralala-theme");
  localStorage.removeItem("tralala-theme-kit");
  const auth = {
    actor: null,
    loading: false,
    login: () => Promise.reject(new Error("not in this test")),
    logout: () => Promise.resolve(),
    refresh: () => Promise.resolve(null),
    addressForgotten: false,
    signOutLocally: () => undefined,
  };
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AuthContext.Provider value={auth}>
        <ThemeProvider>
          <AppearanceCard />
        </ThemeProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

describe("the browser's theme colour", () => {
  afterEach(() => {
    document.head.querySelectorAll('meta[name="theme-color"]').forEach((meta) => meta.remove());
  });

  it.each(
    THEME_KITS.flatMap((kit) => [[kit.value, "dark"] as const, [kit.value, "light"] as const]),
  )("is %s's %s background as index.css sets it", (kit, mode) => {
    expect(KIT_COLOURS[kit][mode].background).toBe(kitToken(kit, mode, "background"));
  });

  it("follows the chosen kit and mode", async () => {
    const meta = themeColourMeta();
    const user = renderAppearance();
    expect(meta.content).toBe(kitToken("carenomad", "dark", "background"));

    await user.click(screen.getByRole("radio", { name: /^MatchMap/ }));
    expect(meta.content).toBe(kitToken("matchmap", "dark", "background"));

    await user.click(screen.getByRole("radio", { name: /^Light/ }));
    expect(meta.content).toBe(kitToken("matchmap", "light", "background"));

    await user.click(screen.getByRole("radio", { name: /^Classic/ }));
    expect(meta.content).toBe(kitToken("classic", "light", "background"));
  });
});
