import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { CardChecklists } from "@/features/cards/CardChecklists";
import { CardComments } from "@/features/cards/CardComments";
import { useCardComments } from "@/features/cards/useCardComments";
import { LoopKanban } from "@/features/loops/LoopKanban";
import { CARD_ID, CARD_PATH, ticketCard } from "./msw/cards";
import { apiPath, failure, ok } from "./msw/envelope";
import { BOARD_ID, LOOP_ID, LOOP_PATH, NOW } from "./msw/loops";
import { server } from "./msw/server";
import { COLUMNS } from "./msw/ticketView";

/**
 * A server that holds each POST to `path` until the test calls `answer`, records the body and the
 * `Idempotency-Key` of each, and answers with `reply`, or with a 503 while `state.down` is set.
 */
function heldPosts(path: string, reply: (body: unknown) => unknown) {
  const state: {
    sent: { key: string | null; body: unknown }[];
    down: boolean;
    answer: () => void;
  } = { sent: [], down: false, answer: () => undefined };
  server.use(
    http.post(apiPath(path), async ({ request }) => {
      const body: unknown = await request.json();
      state.sent.push({ key: request.headers.get("Idempotency-Key"), body });
      await new Promise<void>((resolve) => {
        state.answer = resolve;
      });
      return state.down ? failure(503, "unavailable", "Try again") : ok(reply(body));
    }),
  );
  return state;
}

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>{children}</ToastProvider>
    </QueryClientProvider>,
  );
}

/** The comment section of the Ticket's dialog, over a server that holds each comment. */
function Comments() {
  const comments = useCardComments({
    boardId: BOARD_ID,
    loopId: LOOP_ID,
    cardId: CARD_ID,
    refresh: () => undefined,
    onError: () => undefined,
  });
  return (
    <CardComments
      live={false}
      mentions={[]}
      retrying={false}
      onRetryMention={() => undefined}
      comments={[]}
      comment={comments.comment}
      onCommentChange={comments.changeComment}
      onCloseSuggestions={comments.closeSuggestions}
      suggestions={comments.suggestions}
      mentionIndex={comments.mentionIndex}
      onMentionIndexChange={comments.setMentionIndex}
      onChooseAgent={comments.chooseAgent}
      commentField={comments.commentField}
      onSubmitComment={comments.submitComment}
      sending={comments.sending}
    />
  );
}

function renderComments() {
  server.use(
    http.get(apiPath("/agents/directory"), () => ok([])),
    http.get(apiPath(`${CARD_PATH}/mentions`), () => ok([])),
  );
  const state = heldPosts(`${CARD_PATH}/comments`, (body) => ({
    id: "comment-1",
    card_id: CARD_ID,
    actor_id: "actor-ada",
    actor_name: "Ada",
    actor_type: "user",
    content: JSON.stringify(body),
    created_at: NOW,
    updated_at: NOW,
    after_loop_completed: false,
  }));
  wrap(<Comments />);
  return { state, user: userEvent.setup() };
}

const send = () => screen.getByRole("button", { name: "Send comment" });
const box = () => screen.getByLabelText("New comment");

describe("a comment is sent once", () => {
  it("sends one request for a double press, held until it is answered", async () => {
    const { state, user } = renderComments();
    await user.type(box(), "Looks good");
    await user.dblClick(send());
    await user.keyboard("{Control>}{Enter}{/Control}");

    await waitFor(() => {
      expect(state.sent).toHaveLength(1);
    });
    expect(send()).toHaveAttribute("aria-disabled", "true");
    expect(state.sent[0]?.body).toEqual({ content: "Looks good" });
    expect(state.sent[0]?.key).toMatch(/^[0-9a-f]{32}$/);

    state.answer();
    await waitFor(() => {
      expect(box()).toHaveValue("");
    });
    expect(send()).not.toHaveAttribute("aria-disabled");
    expect(state.sent).toHaveLength(1);
  });

  it("sends the same key again for the same text, and a new one for a changed text", async () => {
    const { state, user } = renderComments();
    state.down = true;
    await user.type(box(), "Ship it");
    await user.click(send());
    await waitFor(() => {
      expect(state.sent).toHaveLength(1);
    });
    state.answer();
    await waitFor(() => {
      expect(send()).not.toHaveAttribute("aria-disabled");
    });

    // The answer was lost: the same comment is sent again under the same key.
    await user.click(send());
    await waitFor(() => {
      expect(state.sent).toHaveLength(2);
    });
    state.answer();
    await waitFor(() => {
      expect(send()).not.toHaveAttribute("aria-disabled");
    });
    expect(state.sent[1]?.key).toBe(state.sent[0]?.key);

    await user.type(box(), " now");
    await user.click(send());
    await waitFor(() => {
      expect(state.sent).toHaveLength(3);
    });
    expect(state.sent[2]?.key).not.toBe(state.sent[0]?.key);
    state.answer();
  });
});

describe("a new card on the Kanban is sent once", () => {
  function renderKanban() {
    const state = heldPosts(`${LOOP_PATH}/cards`, () =>
      ticketCard({ id: "card-9", title: "Audit logins", ticket_key: null, kind: "manual" }),
    );
    wrap(
      <LoopKanban
        boardId={BOARD_ID}
        loopId={LOOP_ID}
        lists={COLUMNS}
        cardsByList={{}}
        matchingIds={null}
        readOnly={false}
        onOpenCard={() => undefined}
        onListsChanged={() => undefined}
        onCardsChanged={() => undefined}
      >
        {null}
      </LoopKanban>,
    );
    const backlog = screen.getByRole("region", { name: "Column Backlog" });
    return { state, backlog, user: userEvent.setup() };
  }

  it("sends one request with an idempotency key for Enter and a double press", async () => {
    const { state, backlog, user } = renderKanban();
    await user.click(within(backlog).getByRole("button", { name: "Add card" }));
    const title = within(backlog).getByLabelText("New card in Backlog");
    await user.type(title, "Audit logins{Enter}{Enter}");
    const add = within(backlog).getByRole("button", { name: "Add card" });
    await user.dblClick(add);

    await waitFor(() => {
      expect(state.sent).toHaveLength(1);
    });
    expect(add).toHaveAttribute("aria-disabled", "true");
    expect(state.sent[0]?.body).toEqual({ list_id: "list-1", title: "Audit logins" });
    expect(state.sent[0]?.key).toMatch(/^[0-9a-f]{32}$/);

    state.answer();
    await waitFor(() => {
      expect(within(backlog).queryByLabelText("New card in Backlog")).not.toBeInTheDocument();
    });
    expect(state.sent).toHaveLength(1);
  });

  it("keeps the title and its key when the card was not made", async () => {
    const { state, backlog, user } = renderKanban();
    state.down = true;
    await user.click(within(backlog).getByRole("button", { name: "Add card" }));
    await user.type(within(backlog).getByLabelText("New card in Backlog"), "Audit logins{Enter}");
    await waitFor(() => {
      expect(state.sent).toHaveLength(1);
    });
    state.answer();
    expect(await screen.findByText("Could not create ticket")).toBeInTheDocument();
    expect(within(backlog).getByLabelText("New card in Backlog")).toHaveValue("Audit logins");

    state.down = false;
    await user.click(within(backlog).getByRole("button", { name: "Add card" }));
    await waitFor(() => {
      expect(state.sent).toHaveLength(2);
    });
    expect(state.sent[1]?.key).toBe(state.sent[0]?.key);
    state.answer();
  });
});

describe("a new checklist or item is sent once", () => {
  it("holds each Add while what it adds is on its way", async () => {
    const onAddChecklist = vi.fn<(title: string) => void>();
    const onAddItem = vi.fn<(checklistId: string, text: string) => void>();
    const checklist = { id: "list-a", card_id: CARD_ID, title: "Release", position: 0, items: [] };
    render(
      <CardChecklists
        level={3}
        checklists={[checklist]}
        checklistTitle="Rollout"
        onChecklistTitleChange={() => undefined}
        onAddChecklist={onAddChecklist}
        addingChecklist
        itemText={{ "list-a": "Tag the build" }}
        onItemTextChange={() => undefined}
        onAddItem={onAddItem}
        addingItemTo="list-a"
        onToggleItem={() => undefined}
      />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Add checklist" }));
    await user.click(screen.getByRole("button", { name: "Add item to Release" }));
    expect(screen.getByRole("button", { name: "Add checklist" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    expect(onAddChecklist).not.toHaveBeenCalled();
    expect(onAddItem).not.toHaveBeenCalled();
  });
});
