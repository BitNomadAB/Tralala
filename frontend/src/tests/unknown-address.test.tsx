import { render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { App } from "@/app/App";
import { server } from "./msw/server";
import { memberSession } from "./msw/session";

// The login page's own module is loaded before the test, as a browser has its chunk cached.
beforeAll(async () => {
  await import("@/features/auth/LoginPage");
});

afterEach(() => {
  window.history.replaceState(null, "", "/");
});

// The whole app, as main.tsx renders it: the app has no page of its own for an address it does not
// know. Such an address goes to the dashboard, and a visitor who is not signed in is sent on to the
// sign-in page, which is where an AI client that opened the address reads where to go.
describe("an address the app does not know, opened without a session", () => {
  it("ends on the sign-in page, with the line that points an AI client at /llms.txt", async () => {
    window.history.replaceState(null, "", "/no-such-page");
    const member = memberSession();
    member.state.signedIn = false;
    server.use(...member.handlers);
    render(<App />);

    const link = await screen.findByRole("link", { name: "Read how to connect" });
    expect(link).toHaveAttribute("href", "/llms.txt");
    expect(screen.getByRole("form", { name: "Sign in" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/login");
  });
});
