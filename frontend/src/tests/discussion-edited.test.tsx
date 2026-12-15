import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { DiscussionMessage } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";
import { discussion } from "./msw/discussions";
import { PAGE_URL, renderDiscussion } from "./renderDiscussion";

const EDITED_AT = "2026-11-08T11:30:00Z";

function comment(id: string, extra: Partial<DiscussionMessage>): DiscussionMessage {
  const base = discussion().messages[4];
  if (!base) throw new Error("The fixture has no reply");
  return { ...base, id, ...extra };
}

describe("an edited message", () => {
  it("says it was edited and when, in For you and in Raw text", async () => {
    const edited = comment("m-edited", { content: "Corrected later.", edited_at: EDITED_AT });
    const { user } = await renderDiscussion(
      discussion({ messages: [...discussion().messages, edited] }),
      PAGE_URL,
    );
    const mark = `Edited ${formatDateTime(EDITED_AT)}`;
    const items = within(screen.getByRole("list", { name: "Comments" })).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).not.toHaveTextContent("Edited");
    expect(items[1]).toHaveTextContent(mark);
    expect(items[1]).toHaveTextContent("Corrected later.");
    await user.click(screen.getByRole("tab", { name: "For AI" }));
    const transcript = within(screen.getByRole("list", { name: "Transcript" }));
    expect(transcript.getAllByRole("listitem").at(-1)).toHaveTextContent(mark);
  });

  it("shows no mark on a message that was never edited", async () => {
    const plain = comment("m-plain", { content: "Written once.", edited_at: null });
    await renderDiscussion(discussion({ messages: [...discussion().messages, plain] }), PAGE_URL);
    const comments = screen.getByRole("list", { name: "Comments" });
    expect(comments).toHaveTextContent("Written once.");
    expect(comments).not.toHaveTextContent("Edited");
  });
});
