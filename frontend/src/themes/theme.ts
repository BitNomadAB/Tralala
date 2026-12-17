export type ThemeMode = "dark" | "light" | "system";
export type ThemeKit = "carenomad" | "matchmap" | "classic";

export const THEME_KITS: { value: ThemeKit; label: string; description: string }[] = [
  {
    value: "carenomad",
    label: "CareNomad",
    description: "Midnight navy with periwinkle light",
  },
  {
    value: "matchmap",
    label: "MatchMap",
    description: "Ink-blue night with ember orange",
  },
  {
    value: "classic",
    label: "Classic",
    description: "The original flat palette, no ambient motion",
  },
];

/**
 * A kit's colours that are drawn outside its stylesheet, where the kit on <html> may be another
 * one: the browser's frame, and the kit's swatch in Settings.
 */
interface KitColours {
  background: string;
  primary: string;
  accent: string;
}

/**
 * Each kit's colours in each mode, as index.css sets them on <html>;
 * src/tests/theme-colour.test.tsx and src/tests/theme-swatches.test.tsx hold the two equal.
 */
export const KIT_COLOURS: Record<ThemeKit, Record<"dark" | "light", KitColours>> = {
  carenomad: {
    dark: { background: "#0a1628", primary: "#4b8bf5", accent: "#7ba7ff" },
    light: { background: "#f2f6fc", primary: "#2f6fe4", accent: "#1f5fd0" },
  },
  matchmap: {
    dark: { background: "#0b1326", primary: "#ff7043", accent: "#ffb59f" },
    light: { background: "#fff8f6", primary: "#d8461f", accent: "#b3401f" },
  },
  classic: {
    dark: { background: "#0b0f14", primary: "#669bff", accent: "#1d9bf0" },
    light: { background: "#f6f7f9", primary: "#134fd1", accent: "#0a6ebe" },
  },
};

const STORAGE_KEY = "tralala-theme";
const KIT_KEY = "tralala-theme-kit";

export function readStoredTheme(): ThemeMode {
  const stored = typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_KEY) : null;
  return stored === "light" || stored === "dark" || stored === "system" ? stored : "dark";
}

export function readStoredKit(): ThemeKit {
  const stored = typeof localStorage !== "undefined" ? localStorage.getItem(KIT_KEY) : null;
  return stored === "matchmap" || stored === "carenomad" || stored === "classic"
    ? stored
    : "carenomad";
}

/** This browser's cache of the choice, read back by `readStoredTheme` and `readStoredKit`. */
export function storeTheme(mode: ThemeMode, kit: ThemeKit): void {
  localStorage.setItem(STORAGE_KEY, mode);
  localStorage.setItem(KIT_KEY, kit);
}

export function resolveTheme(mode: ThemeMode, prefersDark: boolean): "dark" | "light" {
  if (mode === "system") return prefersDark ? "dark" : "light";
  return mode;
}

/** The palette on <html>, and the colour the browser gives its own frame (index.html's meta). */
export function applyTheme(theme: "dark" | "light", kit: ThemeKit = "carenomad"): void {
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.themeKit = kit;
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", KIT_COLOURS[kit][theme].background);
}
