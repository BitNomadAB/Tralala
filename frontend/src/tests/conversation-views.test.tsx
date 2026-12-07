import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { DiscussionMessage } from "@/lib/types";
import { discussion } from "./msw/discussions";
import { renderDiscussion } from "./renderDiscussion";

function msg(overrides: Partial<DiscussionMessage>): DiscussionMessage {
  return {
    id: "m-1",
    parent_message_id: null,
    author_actor_id: "key-1",
    author_type: "agent",
    author_name: "Worker Key",
    author_role: null,
    content: "Technical details.",
    human_content: null,
    status: "posted",
    model: null,
    round_number: 0,
    created_at: "2026-12-01T10:00:00Z",
    answer: null,
    after_closed: false,
    ref_ticket: null,
    routing: null,
    ...overrides,
  };
}

describe("DiscussionView For you / For AI views", () => {
  it("shows simplified human text by default and reveals technical text in For AI", async () => {
    const user = userEvent.setup();
    await renderDiscussion(
      discussion({
        card_id: null,
        title: "API refactoring",
        goal: "Refactor backend/app/api/v1/routes.py using snake_case_helper().",
        human_goal: "We want to split a large server file into smaller, clearer pieces.",
        created_by_name: "Worker Key",
        messages: [
          msg({
            id: "m-open",
            content: "Refactor backend/app/api/v1/routes.py using snake_case_helper().",
            human_content: "We want to split a large server file into smaller, clearer pieces.",
          }),
          msg({
            id: "m-reply",
            author_actor_id: "key-2",
            author_name: "Review Key",
            content: "Confirmed `routes.py` can split cleanly into `discussions.py`.",
            human_content: "Confirmed that the split is clean and low risk.",
            created_at: "2026-12-01T10:05:00Z",
          }),
          msg({
            id: "m-human",
            author_actor_id: "user-1",
            author_type: "user",
            author_name: "Ada",
            content: "Looks good to me.",
            human_content: null,
            created_at: "2026-12-01T10:10:00Z",
          }),
        ],
      }),
    );

    const forYouPanel = screen.getByRole("tabpanel", { name: "For you" });
    expect(
      screen.getByText("We want to split a large server file into smaller, clearer pieces."),
    ).toBeInTheDocument();
    expect(
      within(forYouPanel).getByText("Confirmed that the split is clean and low risk."),
    ).toBeInTheDocument();
    expect(within(forYouPanel).getByText("Looks good to me.")).toBeInTheDocument();
    expect(within(forYouPanel).queryByText(/snake_case_helper/)).toBeNull();

    await user.click(screen.getByRole("tab", { name: "For AI" }));
    const aiPanel = screen.getByRole("tabpanel", { name: "For AI" });
    expect(aiPanel).toBeVisible();
    expect(within(aiPanel).getByText(/snake_case_helper/)).toBeInTheDocument();
    expect(within(aiPanel).getByText(/Confirmed `routes\.py`/)).toBeInTheDocument();
  });

  it("falls back seamlessly to stored goal and content for legacy threads without human fields", async () => {
    await renderDiscussion(
      discussion({
        card_id: null,
        title: "Legacy thread",
        goal: "Original plain question from before dual views.",
        human_goal: null,
        messages: [
          msg({
            id: "m-legacy",
            author_actor_id: "user-1",
            author_type: "user",
            author_name: "Ada",
            content: "Original plain question from before dual views.",
            human_content: null,
          }),
        ],
      }),
    );

    expect(screen.getByText("Original plain question from before dual views.")).toBeInTheDocument();
  });
});
