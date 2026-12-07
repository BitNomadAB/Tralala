import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { http } from "msw";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { TicketFacts } from "@/features/cards/TicketFacts";
import { DiscussionRail } from "@/features/discussions/DiscussionRail";
import { LoopHeader } from "@/features/loops/LoopHeader";
import { LoopList } from "@/features/loops/LoopList";
import { TicketCard } from "@/features/loops/TicketCard";
import { formatDate } from "@/lib/utils";
import { board, loop } from "./msw/boards";
import { ticketCard } from "./msw/cards";
import { discussion } from "./msw/discussions";
import { apiPath, ok } from "./msw/envelope";
import { server } from "./msw/server";
import { MEMBER } from "./msw/session";

const CREATED = "2026-10-05T09:00:00Z";
const UPDATED = "2026-11-12T15:30:00Z";

function withProviders(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <ToastProvider>
          <MemoryRouter>{ui}</MemoryRouter>
        </ToastProvider>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe("visible Created and Last modified dates", () => {
  const createdText = formatDate(CREATED);
  const updatedText = formatDate(UPDATED);

  beforeEach(() => {
    server.use(
      http.get(apiPath("/auth/me"), () => ok(MEMBER)),
      http.get(apiPath("/boards/board-1/loops/loop-dates/readiness"), () =>
        ok({ phases: [], items: [] }),
      ),
    );
  });

  it("shows Created and Last modified on LoopList rows and LoopHeader", () => {
    const sampleLoop = loop("loop-dates", "Stale cleanup", {
      created_at: CREATED,
      updated_at: UPDATED,
    });
    const { unmount } = withProviders(
      <LoopList loops={[sampleLoop]} summaries={new Map()} boardId="board-1" label="Loops" />,
    );
    expect(screen.getByText(createdText)).toBeInTheDocument();
    expect(screen.getByText(updatedText)).toBeInTheDocument();
    unmount();

    withProviders(
      <LoopHeader
        board={board("board-1", "Workspace")}
        loop={sampleLoop}
        summary={undefined}
        view={{
          tab: "kanban",
          doc: "info",
          dialog: null,
          show: vi.fn(),
          closeDialog: vi.fn(),
        }}
        readOnly={false}
        columnCount={3}
        onChanged={vi.fn()}
        onToggleActivity={vi.fn()}
      />,
    );
    expect(screen.getByText(createdText)).toBeInTheDocument();
    expect(screen.getByText(updatedText)).toBeInTheDocument();
  });

  it("shows Created and Last modified on TicketCard and TicketFacts", () => {
    const card = ticketCard({ created_at: CREATED, updated_at: UPDATED });
    const { unmount } = withProviders(
      <ul>
        <TicketCard card={card} overlay />
      </ul>,
    );
    expect(screen.getByText(createdText)).toBeInTheDocument();
    expect(screen.getByText(updatedText)).toBeInTheDocument();
    unmount();

    withProviders(
      <TicketFacts
        card={card}
        readiness={undefined}
        people={[]}
        labels={[]}
        readOnly
        actions={{
          assign: vi.fn(),
          setWorkplace: vi.fn(),
          update: vi.fn(),
        }}
      />,
    );
    expect(screen.getByText("Created")).toBeInTheDocument();
    expect(screen.getByText("Last modified")).toBeInTheDocument();
    expect(screen.getByText(updatedText)).toBeInTheDocument();
  });

  it("shows Started and Last modified on DiscussionRail", () => {
    const sampleDiscussion = discussion({ created_at: CREATED, updated_at: UPDATED });
    withProviders(
      <DiscussionRail
        boardId="board-1"
        discussion={sampleDiscussion}
        stoppedBy={null}
        onControl={vi.fn()}
        busy={false}
        onCopyLink={vi.fn()}
        level={2}
      />,
    );
    expect(screen.getByText("Started")).toBeInTheDocument();
    expect(screen.getByText("Last modified")).toBeInTheDocument();
    expect(screen.getByText(createdText)).toBeInTheDocument();
    expect(screen.getByText(updatedText)).toBeInTheDocument();
  });
});
