import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { HistoryRecordDialog } from "@/features/history/HistoryRecordDialog";
import type { HistoryDetail } from "@/lib/types";
import { apiPath, failure, ok } from "./msw/envelope";
import { server } from "./msw/server";

const RECORD_PATH = apiPath("/boards/board-1/history/h-1");

function detail(envelope: Record<string, unknown>): HistoryDetail {
  return {
    id: "h-1",
    source_kind: "native",
    conformance: "native",
    board_id: "board-1",
    loop_id: "loop-1",
    loop_key: "CH001",
    loop_name: "Checkout",
    qa_status: "accepted",
    completed_at: "2026-11-01T09:00:00Z",
    imported_at: null,
    created_at: "2026-11-01T09:00:00Z",
    content_hash: "a".repeat(64),
    warnings: [],
    label: "",
    without_plan: false,
    envelope,
    artifacts: [],
  };
}

function renderRecord() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <HistoryRecordDialog boardId="board-1" historyId="h-1" onClose={() => undefined} />
      </ToastProvider>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

describe("a history record", () => {
  it("says why it could not be read, and reads it again on Try again", async () => {
    server.use(http.get(RECORD_PATH, () => failure(500, "internal_error", "The board is busy")));
    const user = renderRecord();
    const dialog = await screen.findByRole("dialog", { name: "History record" });
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "The record could not be read: The board is busy",
    );

    server.use(http.get(RECORD_PATH, () => ok(detail({}))));
    await user.click(within(dialog).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("dialog", { name: "Checkout" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("marks a document or a note the snapshot holds no text for as unreadable", async () => {
    server.use(
      http.get(RECORD_PATH, () =>
        ok(
          detail({
            documents: [
              { kind: "analysis", content: "The **analysis** as approved." },
              { kind: "roadmap" },
              { kind: "qa", content: "" },
            ],
            notes: [
              { id: "n-1", author_name: "Ada", content: "Ship it." },
              { id: "n-2", author_name: "Grace" },
            ],
          }),
        ),
      ),
    );
    renderRecord();
    const dialog = await screen.findByRole("dialog", { name: "Checkout" });

    expect(within(dialog).getByRole("group", { name: "analysis text" })).toHaveTextContent(
      "The analysis as approved.",
    );
    expect(within(dialog).getByRole("group", { name: "roadmap text" })).toHaveTextContent(
      "This text could not be read from the snapshot.",
    );
    // A document nobody wrote is left out, as before.
    expect(within(dialog).queryByRole("group", { name: "qa text" })).toBeNull();

    const notes = within(within(dialog).getByRole("group", { name: "Notes text" })).getAllByRole(
      "listitem",
    );
    expect(notes.map((note) => note.textContent)).toEqual([
      "AdaShip it.",
      "GraceThis text could not be read from the snapshot.",
    ]);
  });
});
