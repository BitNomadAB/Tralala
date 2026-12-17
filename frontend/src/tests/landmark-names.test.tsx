import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { AppLayout } from "@/app/AppLayout";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { GenerationRunAside } from "@/features/loops/GenerationRunPanel";
import { ThemeProvider } from "@/themes/ThemeProvider";
import { generationRun } from "./msw/loops";
import { MEMBER } from "./msw/session";

/*
 * A screen reader lists a page's landmarks by name; beside the named ones ("Breadcrumb", "Board
 * activity", "Status and details") a bare "navigation" or "complementary" says nothing of what it
 * holds (WCAG 1.3.1).
 */
describe("the names of the app's landmarks", () => {
  it("names the header's main navigation Main", () => {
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
      <QueryClientProvider client={new QueryClient()}>
        <AuthContext.Provider value={auth}>
          <ThemeProvider>
            <ToastProvider>
              <MemoryRouter>
                <AppLayout />
              </MemoryRouter>
            </ToastProvider>
          </ThemeProvider>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    const main = screen.getByRole("navigation", { name: "Main" });
    expect(main).toContainElement(screen.getByRole("link", { name: "Settings" }));
  });

  it("names the run's steps beside the documents Run steps", () => {
    render(
      <GenerationRunAside
        scope="analysis"
        run={generationRun("running", "generating")}
        onDismiss={undefined}
      />,
    );
    const aside = screen.getByRole("complementary", { name: "Run steps" });
    expect(aside).toContainElement(screen.getByRole("region", { name: "Generation progress" }));
  });
});
