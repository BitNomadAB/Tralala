import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { INFO_STALE_TEXT, INFO_STALE_TITLE } from "@/features/loops/usePlanReview";
import { keys } from "@/lib/queries";
import type { DocumentKind, LoopDocument } from "@/lib/types";
import { apiPath, failure, ok } from "./msw/envelope";
import {
  BOARD_ID,
  DOCUMENTS,
  emptyDocument,
  LOOP_ID,
  LOOP_PATH,
  NOW,
  planningDialogHandlers,
} from "./msw/loops";
import { server } from "./msw/server";
import { renderDocuments } from "./renderDocuments";

/** The documents with Info at revision `number` holding `content`. */
function withInfo(number: number, content: string): Record<DocumentKind, LoopDocument> {
  return {
    ...DOCUMENTS,
    info: {
      ...emptyDocument("info"),
      state: "ready_for_review",
      current_revision_id: `info-rev-${String(number)}`,
      current_revision_number: number,
      current_created_at: NOW,
      current_content: content,
    },
  };
}

/**
 * The Info tab over documents the test changes. The first read of the documents waits for
 * `answerDocuments`, and a later one for `state.held` while it is set; a save is refused as the
 * server refuses it when the revision it names is not the current one, otherwise it writes the next
 * revision and answers with it. `saves` records the revision each save named.
 */
function openInfo(first: Record<DocumentKind, LoopDocument>) {
  const state = {
    documents: first,
    saves: [] as (string | null)[],
    held: null as Promise<void> | null,
  };
  let answerDocuments: () => void = () => undefined;
  const firstAnswer = new Promise<void>((resolve) => {
    answerDocuments = resolve;
  });
  server.use(...planningDialogHandlers().handlers);
  // Used after the handlers above, so these answer before theirs.
  server.use(
    http.get(apiPath(`${LOOP_PATH}/documents`), async () => {
      await firstAnswer;
      if (state.held) await state.held;
      return ok({ loop_id: LOOP_ID, loop_version: 1, documents: state.documents, approvals: {} });
    }),
    http.put(apiPath(`${LOOP_PATH}/documents/info`), async ({ request }) => {
      const body: unknown = await request.json();
      const expected =
        typeof body === "object" && body !== null && "expected_revision_id" in body
          ? body.expected_revision_id
          : undefined;
      const named = typeof expected === "string" ? expected : null;
      state.saves.push(named);
      const current = state.documents.info.current_revision_id;
      if (named !== current) {
        return failure(409, "document_stale", "Info changed since it was loaded", {
          expected_revision_id: named,
          current_revision_id: current,
        });
      }
      const content =
        typeof body === "object" && body !== null && "content" in body ? String(body.content) : "";
      state.documents = withInfo((state.documents.info.current_revision_number ?? 0) + 1, content);
      return ok({ loop_id: LOOP_ID, loop_version: 1, documents: state.documents, approvals: {} });
    }),
  );
  const queryClient = renderDocuments("info");
  /** What "Show the latest" does: the documents are read again. */
  const showLatest = () =>
    queryClient.invalidateQueries({ queryKey: keys.loopDocuments(BOARD_ID, LOOP_ID) });
  return { state, answerDocuments, showLatest, user: userEvent.setup() };
}

const field = () => screen.getByRole("textbox", { name: "Write or revise Info" });

describe("the Info draft and the revision it started from", () => {
  it("offers no field to type in before the documents have answered", async () => {
    const { answerDocuments } = openInfo(withInfo(1, "First intent."));
    expect(screen.getByText("Loading Info…")).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Write or revise Info" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Save as new revision" })).toBeNull();

    answerDocuments();
    await waitFor(() => {
      expect(field()).toBeEnabled();
    });
    expect(field()).toHaveValue("First intent.");
    expect(screen.queryByText("Loading Info…")).toBeNull();
  });

  it("is refused after someone else saved, says so and keeps the text", async () => {
    const { state, answerDocuments, showLatest, user } = openInfo(withInfo(1, "First intent."));
    answerDocuments();
    await waitFor(() => {
      expect(field()).toHaveValue("First intent.");
    });
    await user.type(field(), " Mine.");

    // Someone else saves Info, and the person reads the latest while their draft is open.
    state.documents = withInfo(2, "Second intent.");
    await showLatest();
    expect(await screen.findByText("Second intent.")).toBeInTheDocument();
    expect(field()).toHaveValue("First intent. Mine.");

    await user.click(screen.getByRole("button", { name: "Save as new revision" }));
    expect(await screen.findByText(INFO_STALE_TITLE)).toBeInTheDocument();
    expect(screen.getByText(INFO_STALE_TEXT)).toBeInTheDocument();
    // The save named the revision the draft started from, not the one read later.
    expect(state.saves).toEqual(["info-rev-1"]);
    expect(field()).toHaveValue("First intent. Mine.");

    // Told, with the latest on screen, the person may replace it with their text.
    await user.click(screen.getByRole("button", { name: "Save as new revision" }));
    expect(await screen.findByText("Info saved as a new revision")).toBeInTheDocument();
    expect(state.saves).toEqual(["info-rev-1", "info-rev-2"]);
  });

  it("starts a draft begun right after a save from the revision that save wrote", async () => {
    const { state, answerDocuments, user } = openInfo(withInfo(1, "First intent."));
    answerDocuments();
    await waitFor(() => {
      expect(field()).toHaveValue("First intent.");
    });
    // The documents are not read again until the test lets them.
    let release: () => void = () => undefined;
    state.held = new Promise<void>((resolve) => {
      release = resolve;
    });

    await user.type(field(), " Mine.");
    await user.click(screen.getByRole("button", { name: "Save as new revision" }));
    expect(await screen.findByText("Info saved as a new revision")).toBeInTheDocument();
    await user.type(field(), " More.");
    await user.click(screen.getByRole("button", { name: "Save as new revision" }));

    await waitFor(() => {
      expect(state.saves).toEqual(["info-rev-1", "info-rev-2"]);
    });
    await waitFor(() => {
      expect(state.documents.info.current_revision_number).toBe(3);
    });
    expect(screen.queryByText(INFO_STALE_TITLE)).not.toBeInTheDocument();
    release();
  });

  it("names no revision for the first Info", async () => {
    const { state, answerDocuments, user } = openInfo(DOCUMENTS);
    answerDocuments();
    await waitFor(() => {
      expect(field()).toBeEnabled();
    });
    await user.type(field(), "The first intent.");
    await user.click(screen.getByRole("button", { name: "Save as new revision" }));
    expect(await screen.findByText("Info saved as a new revision")).toBeInTheDocument();
    expect(state.saves).toEqual([null]);
  });
});
