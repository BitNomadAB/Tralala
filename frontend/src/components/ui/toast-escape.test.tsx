import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Dialog, DialogContent, DialogFrame, DialogTitle } from "./dialog";
import { ToastProvider } from "./toast";
import { useToast, type ToastInput } from "./useToast";

/*
 * A modal dialog keeps the keyboard from a toast's Dismiss, so a toast that stays (an error, or
 * one with an action) would cover the dialog's own controls with no way to clear it but closing the
 * dialog (WCAG 2.1.1, 2.4.11). Escape clears the newest such toast first, then closes the dialog.
 */

/** A dialog open from the start with buttons that push toasts from inside it. */
function DialogWithToasts({ frame, onUndo }: { frame: boolean; onUndo: () => void }) {
  const toast = useToast();
  const [open, setOpen] = useState(true);
  const push = (input: ToastInput) => () => {
    toast.push(input);
  };
  const buttons = (
    <>
      <button type="button" onClick={push({ title: "Could not save", variant: "error" })}>
        Save
      </button>
      <button type="button" onClick={push({ title: "Could not move", variant: "error" })}>
        Move
      </button>
      <button type="button" onClick={push({ title: "Link copied", variant: "success" })}>
        Copy link
      </button>
      <button
        type="button"
        onClick={push({ title: "Ticket archived", action: { label: "Undo", onClick: onUndo } })}
      >
        Archive
      </button>
      <input aria-label="Inline title" data-keeps-escape="" />
    </>
  );
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      {frame ? (
        <DialogFrame>
          <DialogTitle>Ticket</DialogTitle>
          {buttons}
        </DialogFrame>
      ) : (
        <DialogContent title="Ticket">{buttons}</DialogContent>
      )}
    </Dialog>
  );
}

function renderDialog(frame: boolean) {
  const onUndo = vi.fn<() => void>();
  render(
    <ToastProvider>
      <DialogWithToasts frame={frame} onUndo={onUndo} />
    </ToastProvider>,
  );
  return { onUndo, user: userEvent.setup() };
}

const dialog = () => screen.queryByRole("dialog", { name: "Ticket" });

describe.each([
  ["DialogFrame", true],
  ["DialogContent", false],
])("Escape in a %s with toasts over it", (_, frame) => {
  it("dismisses the newest toast that stays, one a press, before it closes the dialog", async () => {
    const { user } = renderDialog(frame);
    await user.click(screen.getByRole("button", { name: "Save" }));
    await user.click(screen.getByRole("button", { name: "Move" }));
    const move = screen.getByRole("button", { name: "Move" });
    expect(move).toHaveFocus();

    await user.keyboard("{Escape}");
    expect(screen.queryByText("Could not move")).not.toBeInTheDocument();
    expect(screen.getByText("Could not save")).toBeInTheDocument();
    expect(dialog()).toBeInTheDocument();
    expect(move).toHaveFocus();

    await user.keyboard("{Escape}");
    expect(screen.queryByText("Could not save")).not.toBeInTheDocument();
    expect(dialog()).toBeInTheDocument();

    await user.keyboard("{Escape}");
    expect(dialog()).toBeNull();
  });

  it("dismisses a toast with an action without running the action", async () => {
    const { user, onUndo } = renderDialog(frame);
    await user.click(screen.getByRole("button", { name: "Archive" }));

    await user.keyboard("{Escape}");
    expect(screen.queryByText("Ticket archived")).not.toBeInTheDocument();
    expect(onUndo).not.toHaveBeenCalled();
    expect(dialog()).toBeInTheDocument();
  });

  it("closes the dialog at once over a toast that leaves by itself", async () => {
    const { user } = renderDialog(frame);
    await user.click(screen.getByRole("button", { name: "Copy link" }));
    expect(screen.getByText("Link copied")).toBeInTheDocument();

    await user.keyboard("{Escape}");
    expect(dialog()).toBeNull();
  });
});

describe("Escape in a field that keeps it, inside a DialogFrame with a toast over it", () => {
  it("stays with the field: the toast and the dialog stay", async () => {
    const { user } = renderDialog(true);
    await user.click(screen.getByRole("button", { name: "Save" }));
    screen.getByRole("textbox", { name: "Inline title" }).focus();

    await user.keyboard("{Escape}");
    expect(screen.getByText("Could not save")).toBeInTheDocument();
    expect(dialog()).toBeInTheDocument();
  });
});
