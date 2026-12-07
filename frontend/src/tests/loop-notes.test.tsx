import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { LoopNotesPanel } from "@/features/loops/LoopNotesPanel";
import type { LoopNote } from "@/lib/types";
import { announcer } from "./announcer";
import { apiPath, ok } from "./msw/envelope";
import { BOARD_ID, LOOP, LOOP_ID, LOOP_PATH, NOW } from "./msw/loops";
import { server } from "./msw/server";

function note(id: string, content: string, author = "Ada", type = "user"): LoopNote {
  return {
    id,
    loop_id: LOOP_ID,
    author_actor_id: `${author}-id`,
    author_actor_type: type,
    author_name: author,
    content,
    created_at: NOW,
  };
}

/** The notes the server holds; a POST appends one, as the service does. */
function answerNotes(start: LoopNote[]) {
  const notes = [...start];
  const posted: unknown[] = [];
  server.use(
    http.get(apiPath(`${LOOP_PATH}/notes`), () => ok({ notes, count: notes.length })),
    http.post(apiPath(`${LOOP_PATH}/notes`), async ({ request }) => {
      const body = (await request.json()) as { content: string };
      posted.push(body);
      const added = note(`n-${notes.length + 1}`, body.content);
      notes.push(added);
      return ok(added);
    }),
  );
  return posted;
}

function openPanel(readOnly = false) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <LoopNotesPanel boardId={BOARD_ID} loop={LOOP} readOnly={readOnly} />
      </ToastProvider>
    </QueryClientProvider>,
  );
}

describe("the Loop's notes", () => {
  it("lists the notes oldest first with their author, a worker marked as an agent", async () => {
    answerNotes([
      note("n-1", "Baseline: **master**"),
      note("n-2", "Gates passed", "Worker", "agent"),
    ]);
    openPanel();
    expect(await screen.findByText("Gates passed")).toBeInTheDocument();
    const list = screen.getByRole("list", { name: "Notes" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Ada");
    expect(items[0]).toHaveTextContent("Baseline: master");
    expect(items[1]).toHaveTextContent("Worker (agent)");
    // No dual notes present, so the For you / For AI toggle stays hidden.
    expect(screen.queryByRole("tablist", { name: "Notes view" })).toBeNull();
  });

  it("shows For you text by default on Loop notes and switches to For AI when toggled", async () => {
    answerNotes([
      {
        ...note(
          "n-ai",
          "Merged `feat/demo` (`abc1234`) after running `pytest`.",
          "Worker",
          "agent",
        ),
        human_content: "Merged the completed changes after all checks passed.",
      },
      note("n-human", "Ready for review.", "Ada", "user"),
    ]);
    const user = userEvent.setup();
    openPanel();

    expect(
      await screen.findByText("Merged the completed changes after all checks passed."),
    ).toBeInTheDocument();
    expect(screen.getByText("Ready for review.")).toBeInTheDocument();
    expect(screen.queryByText(/abc1234/)).toBeNull();

    const toggle = screen.getByRole("tablist", { name: "Notes view" });
    await user.click(within(toggle).getByRole("tab", { name: "For AI" }));
    expect(screen.getByText(/abc1234/)).toBeInTheDocument();
    expect(screen.getByText("Ready for review.")).toBeInTheDocument();
  });

  it("adds a note, shows it, says so and puts the focus back in the box", async () => {
    const posted = answerNotes([]);
    openPanel();
    expect(await screen.findByText("No notes yet.")).toBeInTheDocument();
    const user = userEvent.setup();
    expect(screen.getByRole("button", { name: "Add note" })).toBeDisabled();
    // A visible label names the box, not only its placeholder.
    expect(screen.getByText("New note", { selector: "label" })).toBeVisible();
    const box = screen.getByRole("textbox", { name: "New note" });
    await user.type(box, "Deployed to staging");
    await user.click(screen.getByRole("button", { name: "Add note" }));
    expect(await screen.findByText("Deployed to staging")).toBeInTheDocument();
    expect(posted).toEqual([{ content: "Deployed to staging" }]);
    expect(box).toHaveValue("");
    expect(box).toHaveFocus();
    await waitFor(() => {
      expect(announcer()).toHaveTextContent("Note added");
    });
  });

  it("offers no box on a read-only Loop", async () => {
    answerNotes([note("n-1", "Done")]);
    openPanel(true);
    expect(await screen.findByText("Done")).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "New note" })).not.toBeInTheDocument();
  });
});
