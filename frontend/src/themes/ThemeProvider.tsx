import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "@/features/auth/useAuth";
import { api } from "@/lib/api";
import { keys } from "@/lib/queries";
import type { Actor, UserPreferences } from "@/lib/types";
import {
  applyTheme,
  readStoredKit,
  readStoredTheme,
  resolveTheme,
  storeTheme,
  type ThemeKit,
  type ThemeMode,
} from "./theme";
import { ThemeContext } from "./useTheme";

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const { actor } = useAuth();
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<ThemeMode>(() => readStoredTheme());
  const [kit, setKit] = useState<ThemeKit>(() => readStoredKit());
  const appliedActor = useRef<string | null>(null);
  const [prefersDark, setPrefersDark] = useState<boolean>(() =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-color-scheme: dark)").matches
      : true,
  );

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const listener = (event: MediaQueryListEvent) => {
      setPrefersDark(event.matches);
    };
    media.addEventListener("change", listener);
    return () => media.removeEventListener("change", listener);
  }, []);

  const resolved = resolveTheme(mode, prefersDark);

  useEffect(() => {
    applyTheme(resolved, kit);
    storeTheme(mode, kit);
  }, [mode, kit, resolved]);

  // The account's stored preference wins over this browser's cache once it loads.
  useEffect(() => {
    if (!actor) {
      appliedActor.current = null;
      return;
    }
    if (appliedActor.current === actor.id) return;
    appliedActor.current = actor.id;
    const preferences = actor.preferences;
    // A fresh account starts from the default kit rather than inheriting this browser's cache.
    setMode(preferences?.theme_mode ?? "dark");
    setKit(preferences?.theme_kit ?? "carenomad");
  }, [actor]);

  // The saves still to be sent, one after the other, and the account they are for.
  const saves = useRef<Promise<void>>(Promise.resolve());
  const signedIn = useRef<string | null>(null);
  useEffect(() => {
    signedIn.current = actor?.id ?? null;
  }, [actor]);

  /**
   * Saves one choice to the account: only the field that changed, which the server merges into
   * what it holds, so a quick theme and a quick mode never undo each other. The saves go one at a
   * time in the order they were made, so the last choice of a field is the one the server keeps.
   * A save still waiting when the account changes is dropped, never sent for the next account.
   */
  const persist = useCallback(
    (change: Partial<UserPreferences>) => {
      if (!actor) return;
      const owner = actor.id;
      queryClient.setQueryData<Actor>(keys.me, (current) =>
        current
          ? {
              ...current,
              preferences: {
                theme_mode: current.preferences?.theme_mode ?? null,
                theme_kit: current.preferences?.theme_kit ?? null,
                ...change,
              },
            }
          : current,
      );
      saves.current = saves.current
        .then(async () => {
          if (signedIn.current === owner) await api.updatePreferences(change);
        })
        .catch(() => undefined);
    },
    [actor, queryClient],
  );

  const updateMode = useCallback(
    (next: ThemeMode) => {
      setMode(next);
      persist({ theme_mode: next });
    },
    [persist],
  );
  const updateKit = useCallback(
    (next: ThemeKit) => {
      setKit(next);
      persist({ theme_kit: next });
    },
    [persist],
  );
  const value = useMemo(
    () => ({ mode, kit, resolved, setMode: updateMode, setKit: updateKit }),
    [mode, kit, resolved, updateMode, updateKit],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}
