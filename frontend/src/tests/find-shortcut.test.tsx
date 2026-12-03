import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { AnnouncerProvider } from "@/components/ui/announcer";
import { FindField } from "@/features/find/FindField";

/** The field in a page that also has a text input, a textarea and a button to start from. */
function renderPage() {
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <AnnouncerProvider>
        <MemoryRouter initialEntries={["/"]}>
          <FindField />
          <input aria-label="Title" />
          <textarea aria-label="Comment" />
          <button type="button">Save</button>
        </MemoryRouter>
      </AnnouncerProvider>
    </QueryClientProvider>,
  );
  return {
    user: userEvent.setup(),
    field: screen.getByRole("combobox", { name: "Search all boards" }),
    title: screen.getByRole("textbox", { name: "Title" }),
    comment: screen.getByRole("textbox", { name: "Comment" }),
    save: screen.getByRole("button", { name: "Save" }),
  };
}

describe("the keys that open the search field", () => {
  it("shows the shortcut Ctrl E on the field", () => {
    const { field } = renderPage();
    expect(screen.getByText("Ctrl E")).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-keyshortcuts", expect.stringContaining("Control+E"));
  });

  it("moves the focus into the field with Ctrl+E from the page, a button and a text field", async () => {
    const { user, field, title, comment, save } = renderPage();

    await user.keyboard("{Control>}e{/Control}");
    expect(field).toHaveFocus();

    for (const start of [save, title, comment]) {
      start.focus();
      await user.keyboard("{Control>}e{/Control}");
      expect(field).toHaveFocus();
    }
  });

  it("moves the focus into the field with Ctrl+K and with a double Shift outside a text field", async () => {
    const { user, field, save } = renderPage();

    await user.keyboard("{Control>}k{/Control}");
    expect(field).toHaveFocus();

    save.focus();
    await user.keyboard("{Shift}{Shift}");
    expect(field).toHaveFocus();
  });

  it("does nothing on Ctrl+K or a double Shift while a text field has the focus", async () => {
    const { user, field, title, comment } = renderPage();

    for (const start of [title, comment]) {
      start.focus();
      await user.keyboard("{Control>}k{/Control}");
      await user.keyboard("{Shift}{Shift}");
      expect(start).toHaveFocus();
      expect(field).not.toHaveFocus();
    }
  });

  it("does not take Shift used with another key for a double Shift", async () => {
    const { user, field, save } = renderPage();

    save.focus();
    await user.keyboard("{Shift}{Shift>}a{/Shift}");
    expect(save).toHaveFocus();
    expect(field).toHaveValue("");
  });

  it("prevents the browser's own action only when it takes the key", () => {
    const { comment, save } = renderPage();

    // fireEvent answers false when the event's default action was prevented.
    expect(fireEvent.keyDown(comment, { key: "k", ctrlKey: true })).toBe(true);
    expect(fireEvent.keyDown(save, { key: "f", ctrlKey: true })).toBe(true);
    expect(fireEvent.keyDown(comment, { key: "e", ctrlKey: true })).toBe(false);
    expect(fireEvent.keyDown(save, { key: "k", ctrlKey: true })).toBe(false);
  });
});
