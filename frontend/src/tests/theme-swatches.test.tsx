import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AuthContext } from "@/features/auth/useAuth";
import { AppearanceCard } from "@/features/settings/AppearanceCard";
import { parseHex } from "@/lib/contrast";
import { KIT_COLOURS, THEME_KITS } from "@/themes/theme";
import { ThemeProvider } from "@/themes/ThemeProvider";
import { kitToken } from "./kitTokens";

const MODES = ["dark", "light"] as const;

/** A `#rrggbb` colour as the browser writes it back from an inline style. */
function rgb(hex: string): string {
  const channels = parseHex(hex);
  if (!channels) throw new Error(`${hex} is not a hex colour`);
  return `rgb(${channels.join(", ")})`;
}

/** The Appearance card for no account, so nothing is saved. */
function renderAppearance() {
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
}

/** The colours a kit's swatch is drawn in: its ground and its two dots. */
function swatch(label: string): { background: string; primary: string; accent: string } {
  const card = screen.getByRole("radio", { name: new RegExp(`^${label}`) });
  const ground = card.querySelector<HTMLElement>('span[aria-hidden="true"]');
  const [primary, accent] = ground ? [...ground.querySelectorAll<HTMLElement>("span")] : [];
  if (!ground || !primary || !accent) throw new Error(`${label} draws no swatch`);
  return {
    background: ground.style.background,
    primary: primary.style.background,
    accent: accent.style.background,
  };
}

describe("the theme kit swatches", () => {
  it.each(THEME_KITS.flatMap((kit) => MODES.map((mode) => [kit.value, mode] as const)))(
    "name %s's %s primary and accent as index.css sets them",
    (kit, mode) => {
      const { primary, accent } = KIT_COLOURS[kit][mode];
      expect({ primary, accent }).toEqual({
        primary: kitToken(kit, mode, "primary"),
        accent: kitToken(kit, mode, "accent"),
      });
    },
  );

  it.each(THEME_KITS.map((kit) => [kit.label, kit.value] as const))(
    "draw %s in its own night colours",
    (label, kit) => {
      renderAppearance();
      expect(swatch(label)).toEqual({
        background: rgb(kitToken(kit, "dark", "background")),
        primary: rgb(kitToken(kit, "dark", "primary")),
        accent: rgb(kitToken(kit, "dark", "accent")),
      });
    },
  );
});
