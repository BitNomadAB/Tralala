import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { TITLE_HINT } from "@/features/discussions/discussionRowRules";
import { NewDiscussionDialog } from "@/features/discussions/NewDiscussionDialog";
import { boardThread } from "./msw/boardDiscussions";
import { DISCUSSION_ID } from "./msw/discussions";
import { apiPath, failure } from "./msw/envelope";
import { BOARD_ID } from "./msw/loops";
import { server } from "./msw/server";
import { TITLE_INVALID } from "./msw/titleRefusal";
import { BOARD_PAGE_URL, renderDiscussion } from "./renderDiscussion";

const REFUSED = `Error: ${TITLE_INVALID.message} ${TITLE_HINT}`;

function refuseTitle(method: "post" | "patch", path: string) {
  const sent: unknown[] = [];
  const answer = async ({ request }: { request: Request }) => {
    sent.push(await request.json());
    const { status, code, message, details } = TITLE_INVALID;
    return failure(status, code, message, details);
  };
  server.use(
    method === "post" ? http.post(apiPath(path), answer) : http.patch(apiPath(path), answer),
  );
  return sent;
}

describe("a thread's title in the dialogs", () => {
  it("Ask globally takes at most 80 characters, says what a title is, and shows the server's refusal under it", async () => {
    const sent = refuseTitle("post", "/boards/global-1/discussions");
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <NewDiscussionDialog
            open
            global
            boardId="global-1"
            onClose={() => undefined}
            onCreated={() => undefined}
          />
        </ToastProvider>
      </QueryClientProvider>,
    );
    const user = userEvent.setup();
    const dialog = within(await screen.findByRole("dialog", { name: "Ask globally" }));
    const title = dialog.getByRole("textbox", { name: "Title" });
    expect(title).toHaveAttribute("maxLength", "80");
    expect(title).toHaveAccessibleDescription(TITLE_HINT);
    await user.type(title, "Change Banner.tsx");
    await user.type(dialog.getByRole("textbox", { name: "Question" }), "Who changes it?");
    await user.click(dialog.getByRole("button", { name: "Ask" }));
    await waitFor(() => expect(title).toHaveAccessibleDescription(REFUSED));
    expect(title).toHaveFocus();
    expect(sent).toHaveLength(1);
    expect(dialog.queryByRole("alert")).toBeNull();
  });

  it("Edit discussion takes at most 80 characters and shows the server's refusal under the title", async () => {
    const { user } = await renderDiscussion(boardThread(), BOARD_PAGE_URL);
    const sent = refuseTitle("patch", `/boards/${BOARD_ID}/discussions/${DISCUSSION_ID}`);
    await user.click(screen.getByText("More", { selector: "summary" }));
    await user.click(screen.getByRole("button", { name: "Edit discussion" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit discussion" }));
    const title = dialog.getByRole("textbox", { name: "Title" });
    expect(title).toHaveAttribute("maxLength", "80");
    expect(title).toHaveAccessibleDescription(TITLE_HINT);
    await user.clear(title);
    await user.type(title, "Change Banner.tsx");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(title).toHaveAccessibleDescription(REFUSED));
    expect(title).toHaveFocus();
    expect(sent).toEqual([expect.objectContaining({ title: "Change Banner.tsx" })]);
    // Typing again takes the refusal away; the hint stays.
    await user.type(title, "!");
    expect(title).toHaveAccessibleDescription(TITLE_HINT);
  });
});
