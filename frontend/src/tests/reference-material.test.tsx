import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SECRET_WARNING } from "@/features/reference/ReferenceEditor";
import { STALE_MESSAGE } from "@/features/reference/useReferenceDraft";
import { REFERENCE_MAX, revision } from "./msw/reference";
import { renderReferencePage } from "./renderReferencePage";

const FIRST = revision(1, "Use British spelling.");

function editor(): HTMLElement {
  return screen.getByRole("textbox", { name: "Reference material" });
}

function preview(): HTMLElement {
  return screen.getByRole("region", { name: "Preview" });
}

describe("writing the reference material", () => {
  it("shows the current version, who wrote it and the text in the editor and its preview", async () => {
    await renderReferencePage({ current: FIRST });
    expect(screen.getByText(/^Version 1, written by Ada Member/)).toBeInTheDocument();
    expect(editor()).toHaveValue("Use British spelling.");
    expect(within(preview()).getByText("Use British spelling.")).toBeInTheDocument();
  });

  it("updates the preview as the person types, through the shared Markdown renderer", async () => {
    const { user } = await renderReferencePage();
    expect(within(preview()).getByText("Nothing to preview yet")).toBeInTheDocument();

    await user.type(editor(), "# Terms");
    // The renderer's own container, with the heading under the page's section heading.
    expect(preview().querySelector(".prose-card")).not.toBeNull();
    expect(within(preview()).getByRole("heading", { level: 3, name: "Terms" })).toBeVisible();

    await user.type(editor(), "\n\nA **Loop** is one piece of work.");
    expect(within(preview()).getByText("Loop").tagName).toBe("STRONG");
    // Text is never HTML: a tag stays text.
    await user.type(editor(), "\n\n<b>raw</b>");
    expect(within(preview()).getByText("<b>raw</b>")).toBeInTheDocument();
  });

  it("saves over the revision the person read, then shows the new version", async () => {
    const { user, state } = await renderReferencePage({ current: FIRST });
    await user.type(editor(), " Dates are ISO 8601.");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText(/^Version 11, written by Ada Member/)).toBeInTheDocument();
    expect(state.writes).toEqual([
      { content: "Use British spelling. Dates are ISO 8601.", expected_revision_id: "rev-1" },
    ]);
    expect(editor()).toHaveValue("Use British spelling. Dates are ISO 8601.");
    expect(screen.getByRole("button", { name: "Save" })).toHaveAccessibleDescription(
      "No changes to save",
    );
  });

  it("sends no revision on a board without material", async () => {
    const { user, state } = await renderReferencePage();
    expect(screen.getByText("No reference material yet. The agents get none.")).toBeVisible();
    await user.type(editor(), "First text.");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(state.writes).toEqual([{ content: "First text.", expected_revision_id: null }]),
    );
  });

  it("keeps the text and says so when someone else saved meanwhile", async () => {
    const { user, state } = await renderReferencePage({ current: FIRST });
    // Another person saves after the page was read.
    state.current = revision(2, "Their newer text.");

    await user.clear(editor());
    await user.type(editor(), "My text.");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(STALE_MESSAGE);
    expect(state.writes).toEqual([{ content: "My text.", expected_revision_id: "rev-1" }]);
    expect(editor()).toHaveValue("My text.");

    await user.click(screen.getByRole("button", { name: "Load the newest version" }));
    await waitFor(() => expect(editor()).toHaveValue("Their newer text."));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByText(/^Version 2, written by/)).toBeInTheDocument();
  });

  it("warns against secrets, counts the characters and holds Save over the limit", async () => {
    const { user, state } = await renderReferencePage({ current: FIRST });
    expect(screen.getByRole("note")).toHaveTextContent(SECRET_WARNING);
    expect(screen.getByText(`21 of ${REFERENCE_MAX} characters`)).toBeInTheDocument();
    expect(editor()).toHaveAccessibleDescription(`21 of ${REFERENCE_MAX} characters`);

    await user.clear(editor());
    await user.click(editor());
    await user.paste("x".repeat(REFERENCE_MAX + 5));
    expect(screen.getByText(`${REFERENCE_MAX + 5} of ${REFERENCE_MAX} characters`)).toBeVisible();
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toHaveAttribute("aria-disabled", "true");
    expect(save).toHaveAccessibleDescription("The text is 5 characters over the limit.");
    await user.click(save);
    expect(state.writes).toEqual([]);
  });

  it("shows an archived board's material read-only", async () => {
    await renderReferencePage({ current: FIRST }, { status: "archived" });
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(
      within(screen.getByRole("region", { name: "Reference material" })).getByText(
        "Use British spelling.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });
});
