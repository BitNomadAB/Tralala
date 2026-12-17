import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { TicketActions } from "@/features/cards/TicketActions";

const nothing = () => undefined;

/** A Ticket's actions row, a control before it and one after it, as in the Ticket's view. */
function renderActions(onAsk: () => void = nothing) {
  render(
    <>
      <button type="button">Title</button>
      <TicketActions
        primary={null}
        pending={false}
        readOnly={false}
        completed={false}
        waiting={false}
        onWait={nothing}
        onComment={nothing}
        onAddFile={nothing}
        onCopyLink={nothing}
        onAsk={onAsk}
        onReopen={nothing}
        onArchive={nothing}
      />
      <button type="button">Description</button>
    </>,
  );
  return userEvent.setup();
}

const panel = () => screen.queryByRole("list", { name: "More actions" });

/*
 * The panel is drawn over what follows it; left open behind the focus it hides the next control,
 * and Escape there closes the Ticket's dialog instead of it (WCAG 2.4.3, 2.4.11). It closes when
 * the focus leaves it, as the shared Menu does on Tab.
 */
describe("the Ticket's More actions panel", () => {
  it("stays open while Tab moves between its items", async () => {
    const user = renderActions();
    await user.click(screen.getByRole("button", { name: "More actions" }));
    expect(screen.getByRole("button", { name: "Copy link" })).toHaveFocus();

    await user.tab();
    expect(screen.getByRole("button", { name: "Ask the agents" })).toHaveFocus();
    expect(panel()).toBeInTheDocument();
  });

  it("closes when Tab moves on past its last item", async () => {
    const user = renderActions();
    await user.click(screen.getByRole("button", { name: "More actions" }));
    await user.tab();
    await user.tab();
    expect(screen.getByRole("button", { name: "Archive" })).toHaveFocus();

    await user.tab();
    expect(screen.getByRole("button", { name: "Description" })).toHaveFocus();
    expect(panel()).toBeNull();
    expect(screen.getByRole("button", { name: "More actions" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("closes when Shift+Tab moves back out past its button", async () => {
    const user = renderActions();
    await user.click(screen.getByRole("button", { name: "More actions" }));
    await user.tab({ shift: true });
    expect(screen.getByRole("button", { name: "More actions" })).toHaveFocus();
    expect(panel()).toBeInTheDocument();

    await user.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Add file" })).toHaveFocus();
    expect(panel()).toBeNull();
  });

  it("stays open when the focus goes nowhere, so a press on another item still runs it", async () => {
    // Safari and Firefox on macOS do not focus a button a mouse presses: pressing an item blurs
    // the focused one with no related target, and the window losing focus does the same.
    const onAsk = vi.fn<() => void>();
    const user = renderActions(onAsk);
    await user.click(screen.getByRole("button", { name: "More actions" }));
    const first = screen.getByRole("button", { name: "Copy link" });
    expect(first).toHaveFocus();

    fireEvent.blur(first, { relatedTarget: null });
    expect(panel()).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Ask the agents" }));
    expect(onAsk).toHaveBeenCalledTimes(1);
  });
});
