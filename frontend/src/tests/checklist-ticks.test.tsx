import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { CardChecklists } from "@/features/cards/CardChecklists";
import { useCardChecklists } from "@/features/cards/useCardChecklists";
import { api } from "@/lib/api";
import { isRecord } from "@/lib/json";
import { keys } from "@/lib/queries";
import { CARD_ID, CARD_PATH, ticketCard } from "./msw/cards";
import { apiPath, ok } from "./msw/envelope";
import { BOARD_ID, LOOP_ID } from "./msw/loops";
import { server } from "./msw/server";

const CARD_KEY = keys.card(BOARD_ID, LOOP_ID, CARD_ID);
const ITEM = "Tag the build";

/** The checklists of the Ticket's view, over the card as the server answers it. */
function Checklists() {
  const queryClient = useQueryClient();
  const card = useQuery({
    queryKey: CARD_KEY,
    queryFn: () => api.getCard({ boardId: BOARD_ID, loopId: LOOP_ID, cardId: CARD_ID }),
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: CARD_KEY });
  const lists = useCardChecklists({
    boardId: BOARD_ID,
    loopId: LOOP_ID,
    cardId: CARD_ID,
    refresh,
    onError: refresh,
  });
  return (
    <CardChecklists
      level={3}
      checklists={card.data?.checklists ?? []}
      checklistTitle={lists.checklistTitle}
      onChecklistTitleChange={lists.setChecklistTitle}
      onAddChecklist={lists.addChecklist}
      addingChecklist={lists.addingChecklist}
      itemText={lists.itemText}
      onItemTextChange={lists.changeItemText}
      onAddItem={lists.addItem}
      addingItemTo={lists.addingItemTo}
      onToggleItem={lists.toggleItem}
    />
  );
}

/**
 * A card with one unticked item, over a server that holds each tick until the test answers it
 * (`ticks`, in the order they arrived, each with the `completed` it sends) and, while `holdReads`
 * is set, each read of the card, answered with what the server held when the read arrived.
 */
function renderChecklists() {
  const state = {
    completed: false,
    reads: 0,
    holdReads: false,
    heldReads: [] as (() => void)[],
    ticks: [] as { completed: unknown; answer: () => void }[],
  };
  const card = () =>
    ticketCard({
      checklists: [
        {
          id: "checklist-1",
          card_id: CARD_ID,
          title: "Release",
          position: 0,
          items: [
            {
              id: "item-1",
              checklist_id: "checklist-1",
              text: ITEM,
              completed: state.completed,
              position: 0,
            },
          ],
        },
      ],
    });
  server.use(
    http.get(apiPath(CARD_PATH), async () => {
      state.reads += 1;
      const answer = card();
      if (state.holdReads) {
        await new Promise<void>((resolve) => {
          state.heldReads.push(resolve);
        });
      }
      return ok(answer);
    }),
    http.patch(apiPath(`/boards/${BOARD_ID}/checklist-items/item-1`), async ({ request }) => {
      const body: unknown = await request.json();
      const completed = isRecord(body) ? body.completed : undefined;
      await new Promise<void>((resolve) => {
        state.ticks.push({ completed, answer: resolve });
      });
      if (typeof completed === "boolean") state.completed = completed;
      const item = card().checklists[0]?.items[0];
      return ok(item);
    }),
  );
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <Checklists />
    </QueryClientProvider>,
  );
  return { state, queryClient, user: userEvent.setup() };
}

/** Lets whatever is on its way arrive, and the query cache tell its observers. */
async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
  });
}

describe("a tick on a checklist", () => {
  it("is saved in the order it was made, and a second tick is not undone meanwhile", async () => {
    const { state, user } = renderChecklists();
    const box = await screen.findByRole("checkbox", { name: ITEM });

    await user.click(box);
    await user.click(box);
    expect(box).not.toBeChecked();
    await waitFor(() => expect(state.ticks).toHaveLength(1));
    // The second waits until the first has been answered, so the server cannot take them in
    // the other order.
    await settle();
    expect(state.ticks.map((tick) => tick.completed)).toEqual([true]);

    const reads = state.reads;
    state.ticks[0]?.answer();
    await waitFor(() => expect(state.ticks).toHaveLength(2));
    expect(state.ticks.map((tick) => tick.completed)).toEqual([true, false]);
    // Nothing is read between the two, which would show the first tick back for a moment.
    await settle();
    expect(state.reads).toBe(reads);
    expect(box).not.toBeChecked();

    state.ticks[1]?.answer();
    await waitFor(() => expect(state.reads).toBe(reads + 1));
    await settle();
    expect(state.completed).toBe(false);
    expect(box).not.toBeChecked();
  });

  it("is not taken away by a read of the card that was on its way when it was made", async () => {
    const { state, queryClient, user } = renderChecklists();
    const box = await screen.findByRole("checkbox", { name: ITEM });

    // A read leaves, and holds the card as it was: unticked.
    state.holdReads = true;
    void queryClient.invalidateQueries({ queryKey: CARD_KEY });
    await waitFor(() => expect(state.heldReads).toHaveLength(1));
    state.holdReads = false;

    await user.click(box);
    expect(box).toBeChecked();
    await waitFor(() => expect(state.ticks).toHaveLength(1));
    state.heldReads[0]?.();
    await settle();
    expect(box).toBeChecked();

    state.ticks[0]?.answer();
    await waitFor(() => expect(state.completed).toBe(true));
    await settle();
    expect(box).toBeChecked();
  });
});
