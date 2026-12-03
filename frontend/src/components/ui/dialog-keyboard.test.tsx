import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { Dialog, DialogContent, DialogFrame, DialogTitle } from "./dialog";

/*
 * Every dialog can be left from the keyboard (WCAG 2.1.1, 2.1.2) and keeps the focus inside while
 * it is open (WCAG 2.4.3). These hold the shared primitive to that; ESLint keeps every dialog on it.
 */

const KEEPS_ESCAPE = '[role="listbox"], [data-keeps-escape]';

/** A dialog open from the start, closed through `onOpenChange` the way every dialog here is. */
function OpenDialog({ frame = false, children }: { frame?: boolean; children?: ReactNode }) {
  const [open, setOpen] = useState(true);
  return (
    <>
      <button type="button">Before</button>
      <Dialog open={open} onOpenChange={setOpen}>
        {frame ? (
          <DialogFrame>
            <DialogTitle>Framed</DialogTitle>
            <button type="button">First inside</button>
            {children}
            <button type="button">Last inside</button>
          </DialogFrame>
        ) : (
          <DialogContent title="Plain">
            <button type="button">First inside</button>
            {children}
            <button type="button">Last inside</button>
          </DialogContent>
        )}
      </Dialog>
      <button type="button">After</button>
    </>
  );
}

/** A field that keeps Escape while it is edited, and ends the edit on Escape. */
function InlineEditor() {
  const [editing, setEditing] = useState(true);
  if (!editing) return <button type="button">Edit</button>;
  return (
    <input
      aria-label="Keeper"
      data-keeps-escape=""
      onKeyDown={(event) => {
        if (event.key === "Escape") setEditing(false);
      }}
    />
  );
}

/** An open listbox that closes on Escape. */
function OpenListbox() {
  const [open, setOpen] = useState(true);
  if (!open) return <button type="button">Edit</button>;
  return (
    <div
      role="listbox"
      aria-label="Keeper"
      tabIndex={0}
      onKeyDown={(event) => {
        if (event.key === "Escape") setOpen(false);
      }}
    >
      <div role="option" aria-selected={false}>
        One
      </div>
    </div>
  );
}

/** The element that has the focus; the document's body counts as none. */
function focused(): HTMLElement | null {
  const active = document.activeElement;
  return active instanceof HTMLElement && active !== document.body ? active : null;
}

describe("leaving a dialog from the keyboard", () => {
  it.each([
    ["DialogContent", false, "Plain"],
    ["DialogFrame", true, "Framed"],
  ])("closes a %s on Escape", async (_, frame, name) => {
    const user = userEvent.setup();
    render(<OpenDialog frame={frame} />);
    expect(screen.getByRole("dialog", { name })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("gives a DialogContent a Close dialog button, focused first, that Enter closes it with", async () => {
    const user = userEvent.setup();
    render(<OpenDialog />);
    expect(screen.getByRole("button", { name: "Close dialog" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("closes a DialogContent with a press on Close dialog", async () => {
    const user = userEvent.setup();
    render(<OpenDialog />);
    await user.click(screen.getByRole("button", { name: "Close dialog" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it.each([
    ["an element marked data-keeps-escape", <InlineEditor key="editor" />],
    ["an open listbox", <OpenListbox key="listbox" />],
  ])(
    "leaves a DialogFrame open on the first Escape in %s, and closes it on the next",
    async (_, inner) => {
      const user = userEvent.setup();
      render(<OpenDialog frame>{inner}</OpenDialog>);
      const keeper = screen.getByLabelText("Keeper");
      keeper.focus();
      expect(keeper.closest(KEEPS_ESCAPE)).not.toBeNull();

      await user.keyboard("{Escape}");
      const dialog = screen.getByRole("dialog", { name: "Framed" });
      expect(screen.getByRole("button", { name: "Edit" })).toBeInTheDocument();
      expect(document.querySelector(KEEPS_ESCAPE)).toBeNull();

      // Nothing keeps Escape any more: wherever the focus went in the dialog, Escape closes it.
      screen.getByRole("button", { name: "Edit" }).focus();
      expect(dialog).toContainElement(focused());
      await user.keyboard("{Escape}");
      expect(screen.queryByRole("dialog")).toBeNull();
    },
  );

  it.each([
    ["DialogContent", false, "Plain"],
    ["DialogFrame", true, "Framed"],
  ])("keeps Tab and Shift+Tab inside an open %s", async (_, frame, name) => {
    const user = userEvent.setup();
    render(<OpenDialog frame={frame} />);
    const dialog = screen.getByRole("dialog", { name });
    screen.getByRole("button", { name: "First inside" }).focus();
    const reached = new Set<string>();
    for (const shift of [false, true]) {
      for (let press = 0; press < 6; press += 1) {
        await user.tab({ shift });
        const now = focused();
        expect(dialog).toContainElement(now);
        reached.add(now?.textContent ?? "");
      }
    }
    // Tab went round the dialog and reached both ends, never what lies outside it.
    expect(reached).toContain("First inside");
    expect(reached).toContain("Last inside");
    expect(reached).not.toContain("Before");
    expect(reached).not.toContain("After");
  });
});
