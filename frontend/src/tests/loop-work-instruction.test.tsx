import { screen, waitFor, within } from "@testing-library/react";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { WORK_INSTRUCTION_RULE } from "@/features/loops/LoopWorkInstruction";
import type { Loop, LoopWorkInstruction, SavedWorkInstruction } from "@/lib/types";
import { apiPath, failure } from "./msw/envelope";
import { LOOP_PATH } from "./msw/loops";
import { server } from "./msw/server";
import { DEFAULT_TEXT } from "./msw/workInstructionDefault";
import { savedInstruction, workInstructionHandlers } from "./msw/workInstructions";
import { renderLoopPage } from "./renderLoopPage";

const FIRST = savedInstruction(1, {
  name: "Branch only",
  text: "Commit on a branch, nothing more.",
});
const SECOND = savedInstruction(2, {
  name: "Merge and push",
  text: "Merge to master and push it.",
});
/** A Loop that holds a copy of FIRST. */
const HOLDS_FIRST: LoopWorkInstruction = {
  mode: "custom",
  name: FIRST.name,
  text: FIRST.text,
  is_default: false,
  default_text: DEFAULT_TEXT,
};

async function renderSection(
  options: { loop?: LoopWorkInstruction; saved?: SavedWorkInstruction[] } = {},
  stage: Loop["stage"] = "draft",
) {
  const instructions = workInstructionHandlers(options);
  const page = await renderLoopPage("?tab=plan&doc=info", stage, {}, instructions.handlers);
  const section = await screen.findByRole("region", { name: "How far the work goes" });
  return { ...page, section, state: instructions.state };
}

async function select(section: HTMLElement) {
  return within(section).findByRole("combobox", { name: "Work instruction" });
}

describe("the work instruction under Info", () => {
  it("shows the default with its text, what it is for and where to save your own", async () => {
    const { section } = await renderSection();
    expect(await select(section)).toHaveDisplayValue("Default");
    expect(within(section).getByText(DEFAULT_TEXT)).toBeInTheDocument();
    expect(within(section).getByText(WORK_INSTRUCTION_RULE)).toBeInTheDocument();
    expect(within(section).getByRole("link", { name: "Settings" })).toHaveAttribute(
      "href",
      "/settings",
    );
  });

  it("offers the person's own saved instructions between Default and Temporary", async () => {
    const { section } = await renderSection({ saved: [SECOND, FIRST] });
    const field = await select(section);
    await waitFor(() =>
      expect(
        within(field)
          .getAllByRole("option")
          .map((option) => option.textContent),
      ).toEqual(["Default", "Branch only", "Merge and push", "Temporary"]),
    );
    expect(within(field).getByRole("group", { name: "Your saved instructions" })).toBeVisible();
    expect(within(section).queryByRole("link", { name: "Settings" })).toBeNull();
  });

  it("saves a saved instruction as soon as it is chosen and shows its text", async () => {
    const { section, state, user } = await renderSection({ saved: [FIRST, SECOND] });
    const field = await select(section);
    await within(field).findByRole("option", { name: "Merge and push" });
    await user.selectOptions(field, "Merge and push");
    expect(await within(section).findByText(SECOND.text)).toBeInTheDocument();
    expect(state.loopWrites).toEqual([
      { mode: "custom", name: "Merge and push", text: SECOND.text },
    ]);
    expect(await screen.findByText("Work instruction saved")).toBeInTheDocument();
    expect(field).toHaveDisplayValue("Merge and push");
  });

  it("goes back to the default when Default is chosen", async () => {
    const { section, state, user } = await renderSection({ loop: HOLDS_FIRST, saved: [FIRST] });
    const field = await select(section);
    await waitFor(() => expect(field).toHaveDisplayValue("Branch only"));
    expect(within(section).getByText(FIRST.text)).toBeInTheDocument();
    await user.selectOptions(field, "Default");
    expect(await within(section).findByText(DEFAULT_TEXT)).toBeInTheDocument();
    expect(state.loopWrites).toEqual([{ mode: "default" }]);
  });

  it("puts the Select back and says why when the choice is refused", async () => {
    const { section, user } = await renderSection({ saved: [FIRST] });
    server.use(
      http.put(apiPath(`${LOOP_PATH}/work-instruction`), () =>
        failure(409, "loop_read_only", "This Loop is read-only"),
      ),
    );
    const field = await select(section);
    await within(field).findByRole("option", { name: "Branch only" });
    await user.selectOptions(field, "Branch only");
    expect(await screen.findByText("This Loop is read-only")).toBeInTheDocument();
    await waitFor(() => expect(field).toHaveDisplayValue("Default"));
    expect(within(section).getByText(DEFAULT_TEXT)).toBeInTheDocument();
  });

  it("opens a text for this Loop alone on Temporary, which only Save sends", async () => {
    const { section, state, user } = await renderSection();
    await user.selectOptions(await select(section), "Temporary");
    const text = within(section).getByRole("textbox", { name: "Temporary work instruction" });
    expect(text).toHaveFocus();
    expect(text).toHaveAttribute("placeholder", DEFAULT_TEXT);
    expect(text).toHaveAttribute("maxLength", "1000");
    expect(state.loopWrites).toEqual([]);
    await user.type(text, "Merge to the release branch only.");
    await user.click(within(section).getByRole("button", { name: "Save" }));
    expect(
      await within(section).findByText("Merge to the release branch only."),
    ).toBeInTheDocument();
    expect(state.loopWrites).toEqual([
      { mode: "temporary", text: "Merge to the release branch only." },
    ]);
    expect(within(section).queryByRole("textbox")).toBeNull();
    expect(await select(section)).toHaveDisplayValue("Temporary");
  });

  it("offers the default text as Temporary's placeholder while another instruction holds", async () => {
    const { section, user } = await renderSection({ loop: HOLDS_FIRST, saved: [FIRST] });
    const field = await select(section);
    await waitFor(() => expect(field).toHaveDisplayValue("Branch only"));
    expect(within(section).queryByText(DEFAULT_TEXT)).toBeNull();
    await user.selectOptions(field, "Temporary");
    const text = within(section).getByRole("textbox", { name: "Temporary work instruction" });
    expect(text).toHaveAttribute("placeholder", DEFAULT_TEXT);
    expect(text).toHaveValue("");
  });

  it("puts the Select back to what the Loop holds on Cancel", async () => {
    const { section, state, user } = await renderSection();
    const field = await select(section);
    await user.selectOptions(field, "Temporary");
    await user.click(within(section).getByRole("button", { name: "Cancel" }));
    expect(field).toHaveDisplayValue("Default");
    expect(within(section).queryByRole("textbox")).toBeNull();
    expect(state.loopWrites).toEqual([]);
    await waitFor(() => expect(field).toHaveFocus());
  });

  it("shows the server's sentence by the text when it refuses it", async () => {
    const { section, user } = await renderSection();
    const sentence = "text: 1200 characters, at most 1000.";
    server.use(
      http.put(apiPath(`${LOOP_PATH}/work-instruction`), () =>
        failure(422, "work_instruction_invalid", `The work instruction is not valid: ${sentence}`, {
          errors: [sentence],
          error_count: 1,
          fields: [{ field: "text", rule: "chars" }],
        }),
      ),
    );
    await user.selectOptions(await select(section), "Temporary");
    const text = within(section).getByRole("textbox", { name: "Temporary work instruction" });
    await user.type(text, "Too long.");
    await user.click(within(section).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(text).toHaveAccessibleDescription(expect.stringContaining(sentence)),
    );
    expect(text).toHaveAttribute("aria-invalid", "true");
    expect(text).toHaveValue("Too long.");
  });

  it("starts a held temporary text from what the Loop holds and saves only a change", async () => {
    const loop: LoopWorkInstruction = {
      mode: "temporary",
      name: null,
      text: "Push the branch.",
      is_default: false,
      default_text: DEFAULT_TEXT,
    };
    const { section, user } = await renderSection({ loop });
    expect(await select(section)).toHaveDisplayValue("Temporary");
    await user.click(within(section).getByRole("button", { name: "Edit temporary text" }));
    const text = within(section).getByRole("textbox", { name: "Temporary work instruction" });
    expect(text).toHaveValue("Push the branch.");
    const save = within(section).getByRole("button", { name: "Save" });
    expect(save).toHaveAttribute("aria-disabled", "true");
    expect(within(section).getByText("Nothing changed yet.")).toBeInTheDocument();
    await user.type(text, " Then open a pull request.");
    expect(save).not.toHaveAttribute("aria-disabled");
  });

  it("offers a custom instruction none of the reader's own matches as kept in this Loop", async () => {
    const loop: LoopWorkInstruction = {
      mode: "custom",
      name: "Team rule",
      text: "Only ever a branch.",
      is_default: false,
      default_text: DEFAULT_TEXT,
    };
    const { section } = await renderSection({ loop, saved: [FIRST] });
    const field = await select(section);
    await waitFor(() => expect(field).toHaveDisplayValue("Team rule (kept in this Loop)"));
    expect(within(section).getByText("Only ever a branch.")).toBeInTheDocument();
  });

  it("shows the mode and the text with no controls in a read-only Loop", async () => {
    const { section } = await renderSection({ loop: HOLDS_FIRST, saved: [FIRST] }, "completed");
    expect(await within(section).findByText("Branch only")).toBeInTheDocument();
    expect(within(section).getByText(FIRST.text)).toBeInTheDocument();
    expect(within(section).queryByRole("combobox")).toBeNull();
    expect(within(section).queryByRole("button")).toBeNull();
  });
});
