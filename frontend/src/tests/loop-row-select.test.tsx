import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthContext } from "@/features/auth/useAuth";
import { LoopList } from "@/features/loops/LoopList";
import { LocationProbe } from "./LocationProbe";
import { loop, summary } from "./msw/boards";
import { MEMBER } from "./msw/session";

/**
 * A Fasttrack board's Loop whose Tickets are all done, which the server's summary says may be
 * closed quickly, so it may be selected for bulk close.
 */
function renderReadyLoop() {
  const ready = summary("loop-1", "Search polish", {
    stage: "in_progress",
    can_quick_close: true,
    tickets: { completed: 2, total: 2 },
  });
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
    <AuthContext.Provider value={auth}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/boards/board-1"]}>
          <LoopList
            loops={[loop("loop-1", "Search polish")]}
            summaries={new Map([["loop-1", ready]])}
            boardId="board-1"
            workflowMode="fasttrack"
            label="Loops"
          />
          <LocationProbe />
        </MemoryRouter>
      </ToastProvider>
    </AuthContext.Provider>,
  );
  return userEvent.setup();
}

/*
 * The row's name link stretches over the whole row, so a press that misses the 16 px box opens the
 * Loop. The box sits in a label above the link whose size is the target (WCAG 2.5.8). jsdom lays
 * nothing out: the label's classes are what gives it its size and its place above the link, and
 * only a browser measures the pixels.
 */
describe("the bulk-close checkbox on a Loop row", () => {
  it("sits in a label above the row's link that is at least 24 by 24 px", () => {
    renderReadyLoop();
    const box = screen.getByRole("checkbox", { name: "Select Search polish for bulk close" });
    const target = box.closest("label");
    expect(target).not.toBeNull();
    expect(target).toHaveClass("relative", "z-10", "h-8", "w-8");
  });

  it("is ticked by a press beside the box, inside its target, and the Loop does not open", async () => {
    const user = renderReadyLoop();
    const box = screen.getByRole("checkbox", { name: "Select Search polish for bulk close" });
    const target = box.closest("label");
    if (!target) throw new Error("the checkbox has no label around it");

    await user.click(target);
    expect(box).toBeChecked();
    expect(screen.getByRole("status", { name: "Location" })).toHaveTextContent("/boards/board-1");
    expect(screen.getByText("1 Loop selected")).toBeInTheDocument();
  });
});
