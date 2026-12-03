import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { AnnouncerProvider } from "@/components/ui/announcer";
import { SkeletonCard, WhenAnswered } from "@/components/ui/placeholder";
import { answered } from "@/lib/answered";
import { useBoard } from "@/lib/queries";
import { board } from "./msw/boards";
import { apiPath, failure, ok } from "./msw/envelope";
import { heldAnswers } from "./msw/held";
import { BOARD_ID } from "./msw/loops";
import { server } from "./msw/server";

describe("answered", () => {
  it("is true only once every query has data or an error", () => {
    expect(answered()).toBe(true);
    expect(answered({ isPending: false })).toBe(true);
    expect(answered({ isPending: true })).toBe(false);
    expect(answered({ isPending: false }, { isPending: true })).toBe(false);
    expect(answered({ isPending: false }, { isPending: false })).toBe(true);
  });
});

/** The board's name, with a rename offered only once the board has answered. */
function BoardName() {
  const query = useBoard(BOARD_ID);
  return (
    <WhenAnswered queries={[query]} what="the board" shape={<SkeletonCard />}>
      {() =>
        query.data ? (
          <>
            <h2>{query.data.name}</h2>
            <button type="button">Rename</button>
          </>
        ) : (
          <p>The board could not be read.</p>
        )
      }
    </WhenAnswered>
  );
}

function renderBoardName() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AnnouncerProvider>
        <BoardName />
      </AnnouncerProvider>
    </QueryClientProvider>,
  );
}

describe("WhenAnswered with a held answer", () => {
  it("draws the placeholder and offers nothing until the board answers, then the board", async () => {
    const answers = heldAnswers();
    server.use(
      http.get(apiPath(`/boards/${BOARD_ID}`), async () => {
        await answers.wait();
        return ok(board(BOARD_ID, "MatchMap"));
      }),
    );
    const { container } = renderBoardName();

    await waitFor(() => {
      expect(answers.holding()).toBe(1);
    });
    expect(container.querySelector('[aria-busy="true"]')).toBeInTheDocument();
    expect(screen.getByText("Loading the board…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Rename" })).not.toBeInTheDocument();

    answers.release();
    expect(await screen.findByRole("heading", { name: "MatchMap" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Rename" })).toBeInTheDocument();
    expect(container.querySelector('[aria-busy="true"]')).not.toBeInTheDocument();
  });

  it("counts a failed answer as answered, so the view says so instead of waiting for ever", async () => {
    const answers = heldAnswers();
    server.use(
      http.get(apiPath(`/boards/${BOARD_ID}`), async () => {
        await answers.wait();
        return failure(500, "internal_error", "Something went wrong.");
      }),
    );
    renderBoardName();
    await waitFor(() => {
      expect(answers.holding()).toBe(1);
    });
    expect(screen.getByText("Loading the board…")).toBeInTheDocument();

    answers.release();
    expect(await screen.findByText("The board could not be read.")).toBeInTheDocument();
    expect(screen.queryByText("Loading the board…")).not.toBeInTheDocument();
  });

  it("answers at once once released, so a later request is not held", async () => {
    const answers = heldAnswers();
    answers.release();
    await expect(answers.wait()).resolves.toBeUndefined();
    expect(answers.holding()).toBe(0);
  });
});
