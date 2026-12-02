import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  answersText,
  answersWord,
  NO_ANSWER,
  noAgentsLine,
} from "@/features/discussions/discussionRules";
import type { Discussion } from "@/lib/types";
import { BOARD_TITLE, boardThread } from "./msw/boardDiscussions";
import { discussion, REPLY } from "./msw/discussions";
import { BOARD_PAGE_URL, renderDiscussion } from "./renderDiscussion";

const KEY = { name: "codex-desktop", type: "user" };
const MIKE = { name: "Mike", type: "user" };

describe("the answers a thread has had", () => {
  it("counts them and names who wrote the newest", () => {
    expect(answersText({ reply_count: 1, last_reply_by: KEY })).toBe("1 answer from codex-desktop");
    expect(answersText({ reply_count: 3, last_reply_by: MIKE })).toBe(
      "3 answers, latest from Mike",
    );
    // A count the server gave without a name still says how many.
    expect(answersText({ reply_count: 2, last_reply_by: null })).toBe("2 answers");
  });

  it("says No answer yet only while nobody but the opener wrote", () => {
    expect(answersText({ reply_count: 0, last_reply_by: null })).toBeNull();
    expect(answersWord({ reply_count: 0, last_reply_by: null })).toBe(NO_ANSWER);
    expect(NO_ANSWER).toBe("No answer yet");
    expect(answersWord({ reply_count: 1, last_reply_by: KEY })).toBe("1 answer from codex-desktop");
  });

  it("says in a thread without agents where the answers are", () => {
    expect(noAgentsLine({ reply_count: 1, last_reply_by: KEY })).toBe(
      "No agents in this discussion. 1 answer from codex-desktop, under Comments.",
    );
    expect(noAgentsLine({ reply_count: 0, last_reply_by: null })).toBe(
      "No agents in this discussion. No answer yet.",
    );
  });
});

/** The board's question with no agents: the opener's question and, unless left out, Grace's reply. */
function peopleThread(answered: boolean): Discussion {
  const people = discussion().messages.filter((message) => message.author_type !== "agent");
  const messages = answered ? people : people.slice(0, 1);
  return boardThread({
    mode: "manual",
    participants: [],
    participant_count: 0,
    synthesis: null,
    positions: [],
    runs: [],
    round_count: 0,
    messages,
    message_count: messages.length,
    reply_count: messages.length - 1,
    last_reply_by: answered ? { name: "Grace Hopper", type: "user" } : null,
  });
}

describe("a thread without agents", () => {
  it("shows a plain reply as an answer in the sign, the status and Who stands where", async () => {
    await renderDiscussion(peopleThread(true), BOARD_PAGE_URL);
    expect(screen.getByRole("heading", { level: 1, name: BOARD_TITLE })).toBeInTheDocument();
    const sign = screen.getByRole("region", { name: "Tralala's suggestion" });
    expect(sign).toHaveTextContent("1 answer from Grace Hopper");
    expect(sign).not.toHaveTextContent(NO_ANSWER);
    expect(screen.getByRole("group", { name: "Status" })).toHaveTextContent(
      "1 answer from Grace Hopper",
    );
    const forYou = screen.getByRole("tabpanel", { name: "For you" });
    expect(forYou).toHaveTextContent(
      "No agents in this discussion. 1 answer from Grace Hopper, under Comments.",
    );
    expect(within(forYou).getByRole("list", { name: "Comments" })).toHaveTextContent(
      REPLY.slice(0, 30),
    );
  });

  it("says No answer yet while only the opener wrote", async () => {
    await renderDiscussion(peopleThread(false), BOARD_PAGE_URL);
    const sign = screen.getByRole("region", { name: "Tralala's suggestion" });
    expect(sign).toHaveTextContent(NO_ANSWER);
    expect(screen.getByRole("group", { name: "Status" })).toHaveTextContent(NO_ANSWER);
    expect(screen.getByRole("tabpanel", { name: "For you" })).toHaveTextContent(
      "No agents in this discussion. No answer yet.",
    );
  });

  it("keeps the agents' positions in a thread they answer in rounds", async () => {
    await renderDiscussion(discussion({ reply_count: 5, last_reply_by: KEY }));
    const sign = screen.getByRole("region", { name: "Tralala's suggestion" });
    expect(sign).toHaveTextContent("Yes, with conditions");
    expect(sign).not.toHaveTextContent("latest from codex-desktop");
    const answers = screen.getByRole("list", { name: "Answers" });
    expect(within(answers).getByRole("listitem", { name: "Delta" })).toHaveTextContent(NO_ANSWER);
  });
});
