import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext, type AuthContextValue } from "@/features/auth/useAuth";
import { LogPage } from "@/features/settings/LogPage";
import type { Actor } from "@/lib/types";
import { LocationProbe } from "./LocationProbe";
import { MEMBER } from "./msw/session";

export const ADMIN: Actor = { ...MEMBER, id: "admin-1", name: "Ada Admin", role: "admin" };

/** What `useAuth` gives a page signed in as `actor`. */
export function authFor(actor: Actor): AuthContextValue {
  return {
    actor,
    loading: false,
    login: () => Promise.resolve(actor),
    logout: () => Promise.resolve(),
    refresh: () => Promise.resolve(actor),
    addressForgotten: false,
    signOutLocally: () => undefined,
  };
}

/** The log page at `address` (a query string included), signed in as `actor`. */
export function renderLogPage(address = "/settings/log", actor: Actor = ADMIN) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={authFor(actor)}>
        <ToastProvider>
          <MemoryRouter initialEntries={[address]}>
            <Routes>
              <Route path="/settings/log" element={<LogPage />} />
            </Routes>
            <LocationProbe />
          </MemoryRouter>
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

/** The query string the address holds now, without its "?". */
export function addressQuery(): string {
  return screen.getByRole("status", { name: "Query" }).textContent.replace(/^\?/, "");
}
