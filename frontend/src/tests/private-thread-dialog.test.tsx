import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TITLE_HINT } from "@/features/discussions/discussionRowRules";
import type { Credential, DiscussionMessage } from "@/lib/types";
import { boardThread } from "./msw/boardDiscussions";
import { discussion } from "./msw/discussions";
import {
  credential,
  CREATED_ID,
  OWN_KEY,
  privateHandlers,
  ROUTE_KEY,
  WRITER_KEY,
} from "./msw/privateThreads";
import { server } from "./msw/server";
import { ASKABLE } from "./msw/ticketDiscussions";
import { TITLE_INVALID } from "./msw/titleRefusal";
import { BOARD_PAGE_URL, BOARD_URL, renderDiscussion } from "./renderDiscussion";

const BLOCKED = "Choose at least one participant besides yourself.";

/** A key's message in the question: an `agent` actor that is none of the question's agents. */
const KEY_MESSAGE: DiscussionMessage = {
  id: "m-key",
  parent_message_id: null,
  author_actor_id: WRITER_KEY.id,
  author_type: "agent",
  author_name: WRITER_KEY.name,
  author_role: null,
  content: "I can check the footer in the repository.",
  status: "posted",
  model: null,
  round_number: 0,
  created_at: "2026-11-08T10:30:00Z",
  answer: null,
  after_closed: false,
  ref_ticket: null,
};

/** The question with a key's message, its page, and the dialog opened from its section. */
async function openDialog(mine: Credential[] = [credential()]) {
  const api = privateHandlers(mine);
  server.use(...api.handlers);
  const question = boardThread({
    messages: [...discussion().messages, KEY_MESSAGE],
    route_keys: [ROUTE_KEY],
  });
  const { user } = await renderDiscussion(question, BOARD_PAGE_URL, [], { agents: ASKABLE });
  await user.click(screen.getByRole("button", { name: "Open a private thread" }));
  const dialog = await screen.findByRole("dialog", { name: "Open a private thread" });
  await within(dialog).findByRole("group", { name: "Agents" });
  return { api, user, dialog: within(dialog) };
}

describe("Open a private thread", () => {
  it("offers agents, people and keys in labelled groups, and holds the button until one is chosen", async () => {
    const { dialog, user } = await openDialog([
      credential(),
      credential({
        id: "c-2",
        actor_id: "key-old",
        name: "Old key",
        actor_name: "Old key",
        revoked_at: "2026-11-01T00:00:00Z",
      }),
    ]);
    const agents = dialog.getByRole("group", { name: "Agents" });
    expect(
      within(agents)
        .getAllByRole("checkbox")
        .map((box) => box.closest("label")?.textContent),
    ).toEqual(["Alpha Product Owner", "Bravo Backend Developer", "Charlie"]);
    const people = dialog.getByRole("group", { name: "People" });
    expect(within(people).getByRole("checkbox", { name: "Grace Hopper" })).not.toBeChecked();
    expect(within(people).queryByRole("checkbox", { name: /Ada Member/ })).toBeNull();
    const keys = dialog.getByRole("group", { name: "Keys" });
    expect(within(keys).getByRole("checkbox", { name: `${OWN_KEY.name} yours` })).toBeVisible();
    expect(
      within(keys).getByRole("checkbox", { name: `${WRITER_KEY.name} wrote here` }),
    ).toBeVisible();
    expect(
      within(keys).getByRole("checkbox", { name: `${ROUTE_KEY.name} works with Shop` }),
    ).toBeVisible();
    expect(within(keys).queryByRole("checkbox", { name: /Old key/ })).toBeNull();

    const submit = dialog.getByRole("button", { name: "Open private thread" });
    expect(submit).toHaveAttribute("aria-disabled", "true");
    expect(submit).toHaveAccessibleDescription(BLOCKED);
    await user.click(within(people).getByRole("checkbox", { name: "Grace Hopper" }));
    expect(submit).not.toHaveAttribute("aria-disabled");
    expect(dialog.queryByText(BLOCKED)).toBeNull();
  });

  it("sends the title, the question and the chosen participants, then opens the new thread", async () => {
    const { api, dialog, user } = await openDialog();
    await user.type(dialog.getByLabelText("Title"), "  The footer, between us ");
    await user.type(dialog.getByLabelText("Question"), "Can we keep the old footer?");
    await user.click(dialog.getByRole("checkbox", { name: "Alpha Product Owner" }));
    await user.click(dialog.getByRole("checkbox", { name: "Grace Hopper" }));
    await user.click(dialog.getByRole("checkbox", { name: `${WRITER_KEY.name} wrote here` }));
    await user.click(dialog.getByRole("checkbox", { name: `${ROUTE_KEY.name} works with Shop` }));
    await user.click(dialog.getByRole("checkbox", { name: `${OWN_KEY.name} yours` }));
    await user.click(dialog.getByRole("button", { name: "Open private thread" }));
    await waitFor(() => expect(api.state.bodies).toHaveLength(1));
    expect(api.state.bodies[0]).toEqual({
      title: "The footer, between us",
      question: "Can we keep the old footer?",
      participants: [
        { kind: "agent", id: "agent-Alpha" },
        { kind: "person", id: "user-2" },
        { kind: "key", id: OWN_KEY.id },
        { kind: "key", id: ROUTE_KEY.actor_id },
        { kind: "key", id: WRITER_KEY.id },
      ],
    });
    await waitFor(() =>
      expect(document.querySelector('output[aria-label="Location"]')).toHaveTextContent(
        `${BOARD_URL}/discussions/${CREATED_ID}`,
      ),
    );
    expect(
      await screen.findByRole("heading", { level: 1, name: "A new private thread" }),
    ).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("says under the field what is missing, and sends nothing", async () => {
    const { api, dialog, user } = await openDialog();
    await user.click(dialog.getByRole("checkbox", { name: "Grace Hopper" }));
    await user.click(dialog.getByRole("button", { name: "Open private thread" }));
    expect(dialog.getByLabelText("Title")).toHaveFocus();
    expect(dialog.getByLabelText("Title")).toHaveAccessibleDescription(
      `Error: Write a title. ${TITLE_HINT}`,
    );
    expect(api.state.bodies).toHaveLength(0);
  });

  it("takes a short title for people and shows the server's title_invalid under it", async () => {
    const { api, dialog, user } = await openDialog();
    const title = dialog.getByLabelText("Title");
    expect(title).toHaveAttribute("maxLength", "80");
    expect(title).toHaveAccessibleDescription(TITLE_HINT);
    api.state.refusal = TITLE_INVALID;
    await user.type(title, "Change Banner.tsx");
    await user.type(dialog.getByLabelText("Question"), "Is the footer right?");
    await user.click(dialog.getByRole("checkbox", { name: "Grace Hopper" }));
    await user.click(dialog.getByRole("button", { name: "Open private thread" }));
    await waitFor(() =>
      expect(title).toHaveAccessibleDescription(`Error: ${TITLE_INVALID.message} ${TITLE_HINT}`),
    );
    expect(title).toHaveFocus();
    expect(dialog.queryByRole("alert")).toBeNull();
  });

  it("names a participant the server no longer knows, in plain words", async () => {
    const { api, dialog, user } = await openDialog();
    api.state.refusal = {
      status: 422,
      code: "participant_unknown",
      message: "A participant must be an enabled local agent, key or person",
      details: { field: "participants", kind: "person", id: "user-2" },
    };
    await user.type(dialog.getByLabelText("Title"), "Between us");
    await user.type(dialog.getByLabelText("Question"), "Is the footer right?");
    await user.click(dialog.getByRole("checkbox", { name: "Grace Hopper" }));
    await user.click(dialog.getByRole("button", { name: "Open private thread" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent(
      "Grace Hopper can no longer take part. Leave them out and try again.",
    );
    expect(screen.getByRole("dialog", { name: "Open a private thread" })).toBeVisible();
  });

  it("says an archived board takes no private thread", async () => {
    const { api, dialog, user } = await openDialog();
    api.state.refusal = { status: 409, code: "board_archived", message: "Board is archived" };
    await user.type(dialog.getByLabelText("Title"), "Between us");
    await user.type(dialog.getByLabelText("Question"), "Is the footer right?");
    await user.click(dialog.getByRole("checkbox", { name: "Grace Hopper" }));
    await user.click(dialog.getByRole("button", { name: "Open private thread" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent(
      "The board is archived, so no private thread can be opened on it.",
    );
  });
});
