import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PROPOSAL_CLOSED_NOTE } from "@/features/reference/useProposalDecision";
import { proposal, revision } from "./msw/reference";
import { renderReferencePage } from "./renderReferencePage";

const CURRENT = revision(1, "Use British spelling.");
const PROPOSED = proposal(2, "Use British spelling. Dates are **ISO 8601**.");

function proposalSection(): HTMLElement {
  return screen.getByRole("region", { name: "Proposal waiting for a decision" });
}

describe("a proposal for the reference material", () => {
  it("is shown beside the current text, both rendered, with who proposed it and when", async () => {
    await renderReferencePage({ current: CURRENT, pending: PROPOSED });
    const section = proposalSection();
    expect(within(section).getByText(/^Version 2, proposed by Coding agent/)).toBeVisible();
    expect(
      within(within(section).getByRole("region", { name: "Text now" })).getByText(
        "Use British spelling.",
      ),
    ).toBeVisible();
    const proposed = within(section).getByRole("region", { name: "Proposed text" });
    expect(within(proposed).getByText("ISO 8601").tagName).toBe("STRONG");
    expect(within(section).getByRole("button", { name: "Approve" })).toBeVisible();
    expect(within(section).getByRole("button", { name: "Reject" })).toBeVisible();
  });

  it("is not shown when nothing waits", async () => {
    await renderReferencePage({ current: CURRENT });
    expect(screen.queryByRole("region", { name: "Proposal waiting for a decision" })).toBeNull();
  });

  it("once approved is the current text, and no proposal waits", async () => {
    const { user, state } = await renderReferencePage({ current: CURRENT, pending: PROPOSED });
    await user.click(within(proposalSection()).getByRole("button", { name: "Approve" }));

    await waitFor(() =>
      expect(screen.queryByRole("region", { name: "Proposal waiting for a decision" })).toBeNull(),
    );
    expect(state.decisions).toEqual(["approve rev-2"]);
    expect(
      screen.getByText(/^Version 2, written by Coding agent .*approved by Ada Member/),
    ).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Reference material" })).toHaveValue(
      PROPOSED.content,
    );
  });

  it("once rejected is gone, and the current text stays", async () => {
    const { user, state } = await renderReferencePage({ current: CURRENT, pending: PROPOSED });
    await user.click(within(proposalSection()).getByRole("button", { name: "Reject" }));

    await waitFor(() =>
      expect(screen.queryByRole("region", { name: "Proposal waiting for a decision" })).toBeNull(),
    );
    expect(state.decisions).toEqual(["reject rev-2"]);
    expect(screen.getByText(/^Version 1, written by Ada Member/)).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Reference material" })).toHaveValue(
      CURRENT.content,
    );
  });

  it("says so when it was replaced meanwhile, and reads the material again", async () => {
    const { user, state } = await renderReferencePage({ current: CURRENT, pending: PROPOSED });
    // A key proposes again after the page was read: the shown proposal is closed.
    state.pending = proposal(3, "A newer proposal.");

    await user.click(within(proposalSection()).getByRole("button", { name: "Approve" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("This proposal is no longer open: it was replaced or decided");
    expect(alert).toHaveTextContent(PROPOSAL_CLOSED_NOTE);
    expect(state.decisions).toEqual(["approve rev-2"]);
    const proposed = await within(proposalSection()).findByText("A newer proposal.");
    expect(proposed).toBeVisible();
    expect(within(proposalSection()).getByText(/^Version 3, proposed by/)).toBeVisible();
  });

  it("says so when the text it was written over changed, and the proposal stays", async () => {
    const based = proposal(2, "A proposal over version 1.", CURRENT.id);
    const { user, state } = await renderReferencePage({ current: CURRENT, pending: based });
    // A person edits the material after the key proposed: the proposal no longer fits.
    state.current = revision(3, "A newer text by a person.");

    await user.click(within(proposalSection()).getByRole("button", { name: "Approve" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "The reference material changed after this proposal was written, so approving it would replace a newer text.",
    );
    expect(state.decisions).toEqual(["approve rev-2"]);
    expect(state.current.content).toBe("A newer text by a person.");
    expect(within(proposalSection()).getByText(/^Version 2, proposed by/)).toBeVisible();
  });

  it("offers no decision on a board that is not in use", async () => {
    await renderReferencePage({ current: CURRENT, pending: PROPOSED }, { status: "archived" });
    expect(within(proposalSection()).queryByRole("button")).toBeNull();
    expect(
      within(proposalSection()).getByText(
        "A signed-in person approves or rejects a proposal on a board in use.",
      ),
    ).toBeVisible();
  });
});
