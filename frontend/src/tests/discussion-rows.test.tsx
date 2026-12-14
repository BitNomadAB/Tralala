import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import {
  copyIdLabel,
  openedByText,
  repliesText,
  shortId,
  shortTitle,
  type DiscussionRowItem,
} from "@/features/discussions/discussionRowRules";
import { DiscussionRows } from "@/features/discussions/DiscussionRows";
import { formatDateTime } from "@/lib/utils";

const THREAD_ID = "31854fda-0c9e-4c4f-9a57-0d1f2b3c4d5e";
const OPENED_AT = "2026-11-07T09:30:00Z";
const LONG_TITLE = `${"A title written before the rule ".repeat(4)}and then some more`;

function row(extra: Partial<DiscussionRowItem> = {}): DiscussionRowItem {
  return {
    id: THREAD_ID,
    threadId: THREAD_ID,
    mark: { word: "No answer yet", tone: "neutral" },
    title: "Which licence do we ship?",
    aside: "Nov 8, 2026",
    openedBy: { name: "codex-desktop", kind: "key" },
    openedAt: OPENED_AT,
    replies: 4,
    ...extra,
  };
}

function renderRows(rows: DiscussionRowItem[]) {
  render(
    <ToastProvider>
      <MemoryRouter>
        <DiscussionRows rows={rows} label="Threads" hrefFor={(entry) => `/t/${entry.threadId}`} />
      </MemoryRouter>
    </ToastProvider>,
  );
  return userEvent.setup();
}

describe("the words of a row", () => {
  it("cuts a title past 80 characters with an ellipsis, on one line", () => {
    expect(shortTitle("  Which\n licence?  ")).toBe("Which licence?");
    expect(shortTitle("x".repeat(80))).toBe("x".repeat(80));
    const cut = shortTitle(LONG_TITLE);
    expect(cut).toHaveLength(80);
    expect(cut.endsWith("…")).toBe(true);
  });

  it("shows eight characters of the id, says who opened it and counts the replies", () => {
    expect(shortId(THREAD_ID)).toBe("31854fda");
    expect(copyIdLabel(THREAD_ID)).toBe("Copy thread id 31854fda");
    expect(openedByText({ name: "Ada", kind: "person" })).toBe("Opened by Ada (person)");
    expect([0, 1, 4].map(repliesText)).toEqual(["No replies", "1 reply", "4 replies"]);
  });
});

describe("a row in a list of discussions", () => {
  it("shows the title as its link, then the id, who opened it, when, the replies and the place", () => {
    renderRows([row({ unread: true, private: true, where: "SES-1-PH01-001 · Platform" })]);
    const item = within(screen.getByRole("list", { name: "Threads" })).getByRole("listitem");
    const link = within(item).getByRole("link");
    expect(link).toHaveAccessibleName("Unread No answer yet Private Which licence do we ship?");
    expect(link).toHaveAttribute("href", `/t/${THREAD_ID}`);
    const copy = within(item).getByRole("button", { name: "Copy thread id 31854fda" });
    expect(copy).toHaveTextContent("31854fda");
    // The button is beside the link, never inside it.
    expect(link).not.toContainElement(copy);
    expect(item).toHaveTextContent(
      `Opened by codex-desktop (key) · ${formatDateTime(OPENED_AT)} · 4 replies · SES-1-PH01-001 · Platform`,
    );
    expect(within(item).getByText(formatDateTime(OPENED_AT))).toHaveAttribute(
      "dateTime",
      OPENED_AT,
    );
    expect(item).toHaveTextContent("Nov 8, 2026");
  });

  it("cuts a title stored before the rule to 80 characters", () => {
    renderRows([row({ title: LONG_TITLE })]);
    const link = screen.getByRole("link");
    expect(link).toHaveTextContent(shortTitle(LONG_TITLE));
    expect(link).not.toHaveTextContent(LONG_TITLE);
  });

  it("reaches the link first and the copy button next, which copies the whole id and says so", async () => {
    const user = renderRows([row()]);
    await user.tab();
    expect(screen.getByRole("link")).toHaveFocus();
    await user.tab();
    const copy = screen.getByRole("button", { name: "Copy thread id 31854fda" });
    expect(copy).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(await screen.findByText("Thread id copied")).toBeInTheDocument();
    expect(await navigator.clipboard.readText()).toBe(THREAD_ID);
  });

  it("gives the whole id to copy by hand when the browser refuses", async () => {
    const user = renderRows([row()]);
    const write = vi.spyOn(navigator.clipboard, "writeText").mockRejectedValueOnce(new Error("no"));
    await user.click(screen.getByRole("button", { name: "Copy thread id 31854fda" }));
    expect(await screen.findByText("The browser did not copy the thread id")).toBeInTheDocument();
    expect(screen.getByText(new RegExp(THREAD_ID))).toBeInTheDocument();
    write.mockRestore();
  });
});
